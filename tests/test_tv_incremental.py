"""Incremental catalogue refresh, offline with the pre-upgrade SQLite schema."""

import asyncio
import json
import time

import httpx
import pytest

from venom_module_smart_home.smart_tv import crawl, jobs, store
from venom_module_smart_home.smart_tv.cache import CatalogCache
from venom_module_smart_home.smart_tv.tmdb import TMDB

DAY = store.DAY
OFFER = {"results": {"PL": {"free": [{"provider_id": 8}]}}}


def seed(path, age, numbers=(1,)):
    stamp = int(time.time()) - age
    with store.database(path, write=True) as db:
        store.put(db, "subscriptions", [8])
        store.put(db, "sync", time.time())
        for n in numbers:
            store.save(
                db,
                dict(
                    id=f"movie-{n}",
                    title="Początek",
                    genres=["SF"],
                    cast=["A"],
                    offers=[{"provider_id": 8, "kind": "flatrate", "link": "old"}],
                ),
            )
        db.execute("UPDATE titles SET refreshed=?", (stamp,))
    return stamp


def test_old_schema_keeps_metadata_but_replaces_offers(tmp_path, monkeypatch):
    path = tmp_path / "test.sqlite"
    stamp = seed(path, DAY + 1)
    calls = []

    async def get(self, route, **params):
        calls.append(route)
        if route.endswith("/watch/providers"):
            assert not params
            return OFFER
        assert "credits" in params["append_to_response"]
        return {"id": 1, "title": "Nowa nazwa", "watch/providers": OFFER}

    monkeypatch.setattr(TMDB, "_get", get)

    def sync():
        item = asyncio.run(TMDB("test", cache=CatalogCache(path, 0)).details("movie-1"))
        with store.database(path, write=True) as db:
            store.save(db, item)
        return item

    title = sync()
    assert title["metadata_at"] == stamp and title["cast"] == ["A"]
    assert title["offers"] == [{"provider_id": 8, "kind": "free"}]
    assert isinstance(sync(), store.CachedTitle)
    assert calls == ["movie/1/watch/providers"]
    with store.database(path, write=True) as db:
        db.execute("UPDATE titles SET refreshed=refreshed-?", (DAY + 1,))
    assert sync()["metadata_at"] == stamp
    assert calls == ["movie/1/watch/providers"] * 2
    with store.database(path, write=True) as db:
        db.execute("UPDATE titles SET data=json_set(data,'$.metadata_at',?)", (stamp - 6 * DAY,))
    assert sync()["title"] == "Nowa nazwa"
    assert calls[-1] == "movie/1"
    # Playback has no cache, even when the last successful refresh was moments ago.
    asyncio.run(TMDB("test").details("movie-1"))
    assert calls[-2:] == ["movie/1", "movie/1"]


def test_mixed_crawl_does_not_extend_unverified_offers(tmp_path, monkeypatch):
    path = tmp_path / "test.sqlite"
    stamp = seed(path, 2 * DAY + 5, (1, 2, 3, 4))
    routes = []

    async def fetch(self, session, route, params):
        assert self.interval == 1
        routes.append(route)
        if route == "discover/movie":
            return {"results": [{"id": i} for i in range(1, 5)], "total_pages": 1}
        if route == "movie/1/watch/providers":
            return OFFER
        if route == "movie/2/watch/providers":
            return {"id": 2}  # incomplete, leave previous timestamp untouched
        if route == "movie/3/watch/providers":
            raise httpx.HTTPStatusError("gone", request=None, response=httpx.Response(404))
        assert route == "movie/4/watch/providers"
        return {"results": {"US": OFFER["results"]["PL"]}}

    monkeypatch.setattr(TMDB, "_fetch", fetch)
    asyncio.run(crawl.step(path, "test"))
    assert len(routes) == 5
    assert [t["id"] for t in store.snapshot(path)["catalog"]] == ["movie-1"]
    with store.database(path) as db:
        rows = db.execute("SELECT id,refreshed,data FROM titles ORDER BY id").fetchall()
        assert rows[1]["refreshed"] == stamp and json.loads(rows[1]["data"])["offers"]
        assert not json.loads(rows[2]["data"])["offers"]
        assert not json.loads(rows[3]["data"])["offers"]
        assert store.get(db, "crawl")["pages"] == 1


def test_incomplete_batch_and_rate_limit_are_retryable(tmp_path, monkeypatch):
    path = tmp_path / "test.sqlite"
    seed(path, DAY + 1)
    client = TMDB("test", cache=CatalogCache(path, 0))

    async def missing(*args, **kwargs):
        return {"id": 3, "results": {}}

    monkeypatch.setattr(client, "_get", missing)
    with pytest.raises(httpx.DecodingError):
        asyncio.run(jobs.hydrate(client, ["movie-1"]))
    store.block_tmdb(path, 900)
    with pytest.raises(httpx.HTTPError, match="tmdb_rate_limited"):
        asyncio.run(TMDB("test", cache=CatalogCache(path, 0)).details("movie-1"))


def test_offer_only_save_preserves_current_cast(tmp_path):
    path = tmp_path / "test.sqlite"
    seed(path, DAY + 1)
    item = CatalogCache(path, 0).title("movie-1")
    with store.database(path, write=True) as db:
        store.save(db, dict(id="movie-1", title="New", cast=["B"], genres=[], offers=[]))
        store.save(db, dict(item, offers=[]))
        assert next(store.library(db))["cast"] == ["B"]
