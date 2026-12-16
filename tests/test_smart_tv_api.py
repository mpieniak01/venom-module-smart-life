import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from venom_core.api import transport_access

from venom_module_smart_home import conversation
from venom_module_smart_home.api import smart_home, smart_tv
from venom_module_smart_home.smart_tv import cache, jobs, store, tmdb

URL = "http://localhost:3300"
TV = "/api/v1/smart-home/smart-tv"


def title(key):
    return dict(
        id=key,
        title={"tv-1": "Devs", "movie-2": "Kosmos"}.get(key, "Inne"),
        year=2020,
        overview="Technologia i nauka",
        poster="",
        genres=["SF"],
        vote=8,
        votes=1100,
        offers=[
            {"provider_id": 8, "kind": "flatrate"},
            {"provider_id": 9, "kind": "rent"},
            {"provider_id": 10, "kind": "free"},
        ],
    )


class Fake:
    def __init__(self, token, *, cache=None):
        self.cache = cache
        assert token == "fake"

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def providers(self):
        return [
            {"id": 8, "name": "Netflix"},
            {"id": 9, "name": "Prime"},
            {"id": 10, "name": "Free"},
        ]

    async def discover(self, providers, new=False, page=1):
        if not providers or page > 1:
            return []
        return [title("movie-2")] if new else [title("tv-1"), title("movie-2")]

    async def search(self, q):
        return [title("tv-3")]

    async def details(self, key):
        return title(key)

    async def resolve(self, row):
        return title("tv-1") if row["title"] == "Devs" else None


@pytest.fixture
def client(tmp_path, monkeypatch):
    app = FastAPI()
    app.add_middleware(transport_access.TransportAccessMiddleware)
    app.include_router(smart_home.router)
    monkeypatch.setattr(smart_tv, "path", lambda: tmp_path / "tv.sqlite3")
    monkeypatch.setattr(smart_tv, "TMDB", Fake)
    monkeypatch.setattr(jobs, "TMDB", Fake)
    monkeypatch.setenv("TMDB_READ_TOKEN", "fake")
    for key in ("STREAMING_AVAILABILITY_KEY", "SMART_TV_LLM_MODEL", "SMART_TV_EMBEDDING_MODEL"):
        monkeypatch.delenv(key, raising=False)
    return TestClient(app, base_url=URL, client=("127.0.0.1", 1), headers={"Origin": URL})


def state(c):
    r = c.get(TV + "/state")
    assert r.headers["cache-control"] == "no-store"
    return r.json()


def ready(c):
    assert c.post(TV + "/sync").status_code == 202
    assert c.put(TV + "/subscriptions", json={"ids": [8, 9]}).is_success
    assert c.post(TV + "/sync").status_code == 202


def test_access_and_configuration(client, monkeypatch):
    monkeypatch.delenv("TMDB_READ_TOKEN")
    assert client.get(TV + "/capabilities").json() == {"enabled": True}
    assert not state(client)["configured"]
    assert client.get(TV + "/export").json()["library"] == []
    assert client.post(TV + "/sync").status_code == 503
    assert client.get(TV + "/state", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert client.delete(TV + "/profile", headers={"Origin": "http://elsewhere"}).status_code == 403
    assert client.post(TV + "/recommendations", json={"context": ""}).json() == []
    assert client.put(TV + "/subscriptions", json={"ids": [666]}).status_code == 422
    assert client.patch(TV + "/titles/tv-1", json={"watched": True}).status_code == 404
    assert client.post(TV + "/import", json={"content": "bad"}).status_code == 422


def test_full_flow(client, monkeypatch):
    ready(client)
    data = state(client)
    assert len(data["recommendations"]) == 2 and not data["updating"]
    assert [t["id"] for t in data["new"]] == ["movie-2"]
    assert all(t["offers"] == [{"provider_id": 8, "kind": "flatrate"}] for t in data["catalog"])
    assert client.post(TV + "/search", json={"q": "Inne"}).json()[0]["id"] == "tv-3"
    assert client.post(TV + "/recommendations", json={"context": "nauka"}).json()
    url = TV + "/titles/tv-1"
    for bad in (
        {},
        {"rating": 11},
        {"rating": 0},
        {"rating": True},
        {"watched": None},
        {"tags": []},
    ):
        assert client.patch(url, json=bad).status_code == 422
    assert client.patch(url, json={"watched": True}).is_success
    assert state(client)["history"][0]["rating"] is None
    assert client.patch(url, json={"rating": 8}).is_success
    assert not any(t["id"] == "tv-1" for t in state(client)["recommendations"])
    assert client.patch(url, json={"rating": 6}).is_success
    assert state(client)["history"][0]["rating"] == 6
    assert client.patch(url, json={"rating": None, "watchlist": True}).is_success
    assert state(client)["watchlist"][0]["rating"] is None
    assert client.put(TV + "/subscriptions", json={"ids": [9]}).is_success
    data = state(client)
    assert not data["catalog"] and not data["recommendations"]
    assert not data["history"][0]["available"]
    assert data["watchlist"][0]["watched"]
    assert client.put(TV + "/subscriptions", json={"ids": [8]}).is_success
    monkeypatch.delenv("TMDB_READ_TOKEN")
    assert client.post(TV + "/search", json={"q": "devs"}).json()[0]["watched"]
    assert client.delete(TV + "/profile").is_success
    assert not state(client)["history"]
    assert client.get(TV + "/export").json() == {"subscriptions": [], "library": []}


def test_repeated_import(client):
    data = {"content": "Title,Year,Rating10,WatchedDate\nDevs,2020,8,2020-06-01\nOther,2000,5,"}
    assert client.post(TV + "/import", json=data).status_code == 202
    result = state(client)
    assert result["history"][0]["rating"] == 8
    assert result["import_result"]["unmatched"] == ["Other"]
    assert client.patch(TV + "/titles/tv-1", json={"rating": 10}).is_success
    assert client.post(TV + "/import", json=data).is_success
    assert client.post(TV + "/import", json=dict(data, watchlist=True)).is_success
    exported = client.get(TV + "/export").json()["library"]
    assert len(exported) == 1 and exported[0]["rating"] == 10 and exported[0]["watchlist"]


def expire_sync():
    with store.database(smart_tv.path(), write=True) as db:
        store.put(db, "sync", 0)


def test_failure_recovery_and_stale(client, monkeypatch):
    ready(client)
    expire_sync()
    failure = AsyncMock(side_effect=httpx.HTTPError("offline"))
    monkeypatch.setattr(Fake, "discover", failure)
    monkeypatch.setattr(Fake, "resolve", failure)
    monkeypatch.setattr(Fake, "search", failure)
    client.post(TV + "/sync")
    assert state(client)["stale"] and state(client)["catalog"]
    assert client.post(TV + "/search", json={"q": "devs"}).json()
    assert client.post(TV + "/search", json={"q": "unknown"}).status_code == 502
    client.post(TV + "/import", json={"content": "Title\nDevs"})
    assert state(client)["import_result"]["failed"]
    with store.database(smart_tv.path(), write=True) as db:
        db.execute("UPDATE titles SET refreshed=0")
    assert not state(client)["catalog"]
    jobs.claim(smart_tv.path(), None)
    assert client.post(TV + "/sync").status_code == 409


def test_play_checks_current_offer_and_never_marks_watched(client, monkeypatch):
    ready(client)
    launch = AsyncMock(return_value={"level": "app"})
    monkeypatch.setattr(smart_tv.playback, "launch", launch)
    data = dict(id="tv-1", provider_id=8, device_id="media_player.tv")
    assert client.post(TV + "/play", json=data).json() == {"level": "app"}
    assert client.post(TV + "/play", json=dict(data, provider_id=9)).status_code == 409
    assert client.post(TV + "/play", json=dict(data, provider_id=10)).status_code == 409
    assert client.post(TV + "/play", json=dict(data, id="tv-10")).status_code == 404
    launch.assert_awaited_once()
    assert not state(client)["history"] and not state(client)["updating"]


def test_pilot_operator_only(client):
    provider = conversation.create_provider(None)
    ctx = SimpleNamespace(operator_access=True)
    assert "Brak" in asyncio.run(provider.handle("/dom smart tv", ctx))
    ready(client)
    assert provider.accepts("Co dziś obejrzeć?", ctx)
    assert "Netflix" in asyncio.run(provider.handle("Co dziś obejrzeć?", ctx))
    ctx.operator_access = False
    assert "Netflix" not in asyncio.run(provider.handle("/dom smart tv", ctx))


def test_new_subscription_offer_and_removal(client, monkeypatch):
    ready(client)
    changed = dict(title("tv-1"), offers=[{"provider_id": 9, "kind": "free"}])
    monkeypatch.setattr(Fake, "details", AsyncMock(return_value=changed))
    expire_sync()
    assert client.post(TV + "/sync").is_success
    assert "tv-1" in {item["id"] for item in state(client)["new"]}
    changed["offers"] = []
    expire_sync()
    assert client.post(TV + "/sync").is_success
    assert "tv-1" not in {item["id"] for item in state(client)["recommendations"]}


def test_deletion_invalidates_outstanding_work(client):
    ready(client)
    path = smart_tv.path()
    rows = [{"title": "Devs"}]
    job = jobs.claim(path, rows)
    with store.database(path) as db:
        revision = store.get(db, "revision")
    assert client.delete(TV + "/profile").is_success
    asyncio.run(jobs.run(path, "fake", job, rows))
    jobs.recalculate(path, revision)
    assert not state(client)["updating"]
    assert not state(client)["catalog"]
    assert not state(client)["history"]


def test_monitor_without_panel_respects_policy_lease_and_profile(client, monkeypatch):
    path = smart_tv.path()
    monkeypatch.delenv("TMDB_READ_TOKEN")
    asyncio.run(smart_tv.monitor())
    monkeypatch.setenv("TMDB_READ_TOKEN", "fake")
    ready(client)
    assert jobs.claim(path, None, scheduled=True) is None
    with store.database(path, write=True) as db:
        store.put(db, "sync", 0)
    with monkeypatch.context() as patch:

        def blocked(**kw):
            raise PermissionError

        patch.setattr(smart_tv, "ensure_module_mutation_allowed", blocked)
        asyncio.run(smart_tv.monitor())
        assert state(client)["stale"]
    with monkeypatch.context() as patch:
        patch.setattr(asyncio, "sleep", AsyncMock(side_effect=asyncio.CancelledError))
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(smart_tv.monitor())
    assert not state(client)["stale"]
    assert client.delete(TV + "/profile").is_success
    assert jobs.claim(path, None, scheduled=True) is None


def test_catalogue_feed_rechecks_availability_and_keeps_saved_titles(client, monkeypatch):
    ready(client)
    client.patch(TV + "/titles/tv-1", json={"watchlist": True})
    monkeypatch.setattr(
        jobs.streaming, "changes", AsyncMock(return_value=(["tv-1", "tv-5"], {"tv-5"}))
    )

    async def details(self, key):
        if key == "tv-1":
            raise httpx.HTTPStatusError("gone", request=None, response=httpx.Response(404))
        return title(key)

    monkeypatch.setattr(Fake, "details", details)
    expire_sync()
    assert client.post(TV + "/sync").is_success
    result = state(client)
    assert "tv-5" in {t["id"] for t in result["new"]}
    assert result["watchlist"][0]["id"] == "tv-1"
    assert result["watchlist"][0]["available"] is False
    assert "tv-1" not in {t["id"] for t in result["catalog"]}


def test_cached_catalog_and_search_budget(client, monkeypatch):
    calls = []
    item = {"id": 1, "media_type": "tv", "name": "Devs", "first_air_date": "2020-03-01"}

    async def fetch(self, session, path, params):
        calls.append(path)
        if path.startswith("watch/providers/"):
            return {"results": [{"provider_id": n, "provider_name": str(n)} for n in (8, 9)]}
        if path.startswith("discover/"):
            return {"results": [item] if path.endswith("/tv") and params["page"] == 1 else []}
        if path == "search/multi":
            return {"results": [item] if params["query"].lower() == "devs" else []}
        if path == "find/tt1234567":
            return {"tv_results": [item]}
        assert path == "tv/1"
        return {
            **item,
            "external_ids": {"imdb_id": "tt1234567"},
            "watch/providers": {"results": {"PL": {"free": [{"provider_id": 8}]}}},
        }

    monkeypatch.setattr(tmdb.TMDB, "_fetch", fetch)
    monkeypatch.setattr(smart_tv, "TMDB", tmdb.TMDB)
    monkeypatch.setattr(jobs, "TMDB", tmdb.TMDB)
    ready(client)
    assert calls.count("tv/1") == 1
    assert sum(path.startswith("watch/providers/") for path in calls) == 2
    calls.clear()
    assert client.put(TV + "/subscriptions", json={"ids": [9, 8]}).is_success
    assert client.post(TV + "/sync").json() == {"updating": False, "cached": True}
    assert state(client)["catalog"]
    assert calls == []
    path = smart_tv.path()
    with store.database(path, write=True) as db:
        db.execute("UPDATE titles SET refreshed=refreshed-3600")
        original = db.execute("SELECT refreshed FROM titles").fetchone()[0]
    for query in ("Devs", "  DEVS ", "devs"):
        assert client.post(TV + "/search", json={"q": query}).json()[0]["id"] == "tv-1"
    assert calls == ["search/multi"]
    for query in ("zero results", "ZERO  RESULTS"):
        assert client.post(TV + "/search", json={"q": query}).json() == []
    assert calls == ["search/multi"] * 2
    calls.clear()
    for _ in range(2):
        data = {"content": "Const,Title,Your Rating\ntt1234567,Devs,8"}
        assert client.post(TV + "/import", json=data).is_success
        assert state(client)["import_result"]["matched"] == 1
    assert calls == ["find/tt1234567"]
    calls.clear()
    assert client.put(TV + "/subscriptions", json={"ids": [9]}).is_success
    assert client.post(TV + "/sync").json()["updating"]
    assert calls and all(name.startswith("discover/") for name in calls)
    assert client.post(TV + "/search", json={"q": "Devs"}).json() == []
    with store.database(path, write=True) as db:
        assert db.execute("SELECT refreshed FROM titles").fetchone()[0] == original
        db.execute("UPDATE titles SET refreshed=0")
    calls.clear()
    client.post(TV + "/search", json={"q": "Devs"})
    assert calls == ["tv/1"]
    calls.clear()
    expire_sync()
    monkeypatch.setattr(jobs.streaming, "changes", AsyncMock(return_value=(["tv-1"], set())))
    client.post(TV + "/sync")
    assert calls.count("tv/1") == 1


def test_cache_expiry_eviction_and_profile_epoch(client, monkeypatch):
    ready(client)
    path = smart_tv.path()
    cached = cache.CatalogCache(path, 0)
    monkeypatch.setattr(cache, "MAX_QUERIES", 2)
    for query in ("one", "two", "three"):
        cached.remember("search", query, [])
    assert cached.lookup("search", "one") is None
    assert cached.lookup("search", "two") == []
    with store.database(path, write=True) as db:
        db.execute("""UPDATE meta SET value=json_set(value, '$.expires', 0)
                   WHERE key GLOB 'lookup:*'""")
    assert cached.lookup("search", "three") is None
    cached.remember("search", "four", [])
    assert client.delete(TV + "/profile").is_success
    cached.remember("search", "late", [])
    assert cached.lookup("search", "late") is None
    assert cached.lookup("search", "four") is None


def test_download_controls_and_daily_counts(client, monkeypatch):
    day = store.today()
    monkeypatch.setattr(store, "today", lambda: day)
    monkeypatch.setattr(store.time, "time", lambda: day.timestamp() + 3600)
    from venom_module_smart_home.smart_tv import crawl

    url = TV + "/downloads"
    assert client.get(url).json()["total"] == 0
    ready(client)
    path = smart_tv.path()
    with store.database(path, write=True) as db:
        store.put(db, "crawl", {"pages": 7, "queue": [["movie", "2020-01-01", "2021-01-01", 2]]})
        db.execute("UPDATE titles SET first_seen=0 WHERE id='tv-1'")
        store.put(db, "sync", 0)
    assert client.put(url, json={"paused": 1}).status_code == 422
    result = client.put(url, json={"paused": True}).json()
    assert result["total"] == 2 and result["movies"] == result["series"] == result["added"] == 1
    assert result["status"] == "paused" and state(client)["paused"]
    assert jobs.claim(path, None, scheduled=True) is None
    asyncio.run(crawl.step(path, "fake"))
    assert client.get(url).json()["pages"] == 7
    assert client.put(url, json={"paused": False}).json()["status"] == "waiting"
    raw = httpx.AsyncClient

    def respond(request):
        return httpx.Response(200, json={"results": []})

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: raw(transport=httpx.MockTransport(respond), **kw)
    )
    monkeypatch.setattr(smart_tv, "TMDB", tmdb.TMDB)
    for _ in range(2):
        assert client.post(TV + "/search", json={"q": "test"}).is_success
    assert client.get(url).json()["requests"] == 1
    with store.database(path, write=True) as db:
        store.put(db, "tmdb_usage", {"2020-01-01": 11})
    assert client.get(url).json()["requests"] == 0


def test_compact_pages_are_stable_while_scanning(client):
    assert client.get(TV + "/catalog?before=1").json()["catalog"] == []
    ready(client)
    with store.database(smart_tv.path(), write=True) as db:
        for i in range(3, 41):
            store.save(db, title(f"tv-{i}"))
        store.save(db, dict(title("movie-45"), offers=[]))
        store.update(db, "tv-1", {"watchlist": True})
    first = client.get(TV + "/state?compact=true").json()
    assert len(first["catalog"]) == 18
    assert first["watchlist"][0]["id"] == "tv-1"
    assert first["recommendations"] == state(client)["recommendations"]
    original = {item["id"] for item in state(client)["catalog"]}
    with store.database(smart_tv.path(), write=True) as db:
        store.save(db, title("movie-100"))
    items = first["catalog"]
    cursor = first["cursor"]
    while cursor:
        page = client.get(TV + f"/catalog?before={cursor}").json()
        items.extend(page["catalog"])
        cursor = page["cursor"]
    assert len(items) == len(original) == 40
    assert {t["id"] for t in items} == original
    assert client.get(TV + "/catalog?before=-1").status_code == 422


def test_tmdb_shared_budget_and_retry(client, monkeypatch):
    day = store.today()
    monkeypatch.setattr(store, "today", lambda: day)
    ready(client)
    path = smart_tv.path()
    clock = [1800000000.0]
    monkeypatch.setattr(store.time, "time", lambda: clock[0])
    assert store.record_request(path) == 0
    assert store.record_request(path) == pytest.approx(0.2)
    clock[0] += 1
    assert tmdb.retry_seconds("invalid") == 900
    assert tmdb.retry_seconds("Fri, 01 Jan 2038 12:00:00 GMT") > 900
    raw = httpx.AsyncClient
    calls = []

    def limited(request):
        calls.append(request.url.path)
        return httpx.Response(429, headers={"Retry-After": "1800"})

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: raw(transport=httpx.MockTransport(limited), **kw)
    )
    monkeypatch.setattr(smart_tv, "TMDB", tmdb.TMDB)
    for query in ("one", "two"):
        assert client.post(TV + "/search", json={"q": query}).status_code == 502
    assert len(calls) == 1
    assert store.statistics(path)["status"] == "limited"
    assert store.statistics(path)["history"][-1]["limited"] == 1
    assert store.statistics(path)["requests"] == 2
    assert client.delete(TV + "/profile").is_success
    assert store.record_request(path) == 1800
    clock[0] += 1801
    assert store.record_request(path) == 0


def test_role_import_edit_clear_and_export(client):
    ready(client)
    url = TV + "/titles/tv-1"
    client.patch(url, json={"rating": 7})
    row = dict(
        tmdb_key="tv-1",
        imdb_id="",
        filmweb_title_id="1",
        filmweb_person_id="22",
        person="Actor",
        character="Person",
        role_rating=10,
    )
    endpoint = TV + "/roles/import"
    assert client.post(endpoint, json=[row, dict(row, imdb_id="tt1234567")]).status_code == 422
    assert not state(client)["history"][0]["roles"]
    assert client.post(endpoint, json=[row]).json()["added"] == 1
    for rating in (0, 11, True):
        assert (
            client.patch(url + "/role", json={"actor": "Actor", "rating": rating}).status_code
            == 422
        )
    assert client.patch(url + "/role", json={"actor": "Other", "rating": 9}).status_code == 404
    assert client.patch(url + "/role", json={"actor": "Actor", "rating": 6}).is_success
    assert client.post(endpoint, json=[row]).json()["added"] == 0
    entry = client.get(TV + "/export").json()["library"][0]
    assert entry["roles"]["Actor"]["rating"] == 6 and entry["rating"] == 7
    assert client.patch(url + "/role", json={"actor": "Actor", "rating": None}).json() == {
        "roles": {}
    }
    with store.database(smart_tv.path(), write=True) as db:
        store.save(db, dict(title("tv-1"), cast=["Other"], characters={"Other": "Part"}))
    assert client.patch(url + "/role", json={"actor": "Other", "rating": 8}).is_success
    assert state(client)["history"][0]["roles"]["Other"]["character"] == "Part"
    assert client.delete(TV + "/profile").is_success
    with store.database(smart_tv.path()) as db:
        assert not store.get(db, "roles")


def test_search_withdrawal_and_deleted_profile(client, monkeypatch):
    ready(client)
    monkeypatch.setattr(Fake, "search", AsyncMock(return_value=[title("tv-1")]))
    gone = httpx.HTTPStatusError("gone", request=None, response=httpx.Response(404))
    monkeypatch.setattr(Fake, "details", AsyncMock(side_effect=gone))
    assert client.post(TV + "/search", json={"q": "Devs"}).json() == []
    assert [t["id"] for t in state(client)["catalog"]] == ["movie-2"]

    async def reset(*args):
        smart_tv.clear()
        raise httpx.HTTPError("offline")

    monkeypatch.setattr(Fake, "search", reset)
    assert client.post(TV + "/search", json={"q": "Kosmos"}).json() == []


def test_play_cannot_cross_profiles(client, monkeypatch):
    ready(client)
    launch = AsyncMock()
    monkeypatch.setattr(smart_tv.playback, "launch", launch)

    async def reset(self, key):
        smart_tv.clear()
        with store.database(smart_tv.path(), write=True) as db:
            store.put(db, "subscriptions", [8])
            store.put(db, "providers", await self.providers())
        return title(key)

    monkeypatch.setattr(Fake, "details", reset)
    data = dict(id="tv-1", provider_id=8, device_id="media_player.tv")
    assert client.post(TV + "/play", json=data).status_code == 409
    launch.assert_not_awaited()
    assert not state(client)["catalog"]


def test_cancel_during_claim_releases_job(client, monkeypatch):
    ready(client)
    expire_sync()

    async def cancel_claim():
        task = asyncio.current_task()
        loop = asyncio.get_running_loop()
        claim = jobs.claim

        def interrupted(*args, **kwargs):
            loop.call_soon_threadsafe(task.cancel)
            return claim(*args, **kwargs)

        monkeypatch.setattr(jobs, "claim", interrupted)
        await smart_tv.monitor()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(cancel_claim())
    assert not state(client)["updating"]
