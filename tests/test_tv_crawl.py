import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from venom_module_smart_home.smart_tv import crawl, store


def test_partition():
    q = [["movie", "2020-01-01", "2020-01-03", 1]]
    assert not crawl.advance(q, 600)
    assert q == [["movie", "2020-01-03", "2020-01-03", 1], ["movie", "2020-01-01", "2020-01-02", 1]]


@pytest.fixture
def crawl_now(monkeypatch):
    now = 1_800_000_000
    monkeypatch.setattr(crawl, "time", SimpleNamespace(time=lambda: now))
    return now


def test_resume_throttle_and_invalidate(tmp_path, monkeypatch, crawl_now):
    path = tmp_path / "test.sqlite"

    def reset():
        with store.database(path, write=True) as db:
            state = store.get(db, "crawl", {})
            store.put(db, "crawl", dict(state, next=0))
            return state

    with store.database(path, write=True) as db:
        store.put(db, "subscriptions", [8])
        store.put(db, "sync", crawl_now)
    calls = []

    async def fetch(self, session, route, params):
        assert self.interval == 1
        calls.append(route)
        if route == "discover/movie":
            return {"results": [{"id": 1}], "total_pages": 2}
        if route == "movie/1":
            return {
                "id": 1,
                "title": "Test",
                "watch/providers": {"results": {"PL": {"free": [{"provider_id": 8}]}}},
            }
        raise httpx.HTTPStatusError(
            "limit", request=None, response=httpx.Response(429, headers={"Retry-After": "1800"})
        )

    monkeypatch.setattr(crawl.TMDB, "_fetch", fetch)

    def step():
        asyncio.run(crawl.step(path, "fake"))

    step()
    step()
    assert calls == ["discover/movie", "movie/1"]
    assert store.snapshot(path)["catalog"][0]["id"] == "movie-1"
    first = reset()
    assert first["queue"][0][0] == "tv" and first["queue"][1][-1] == 2
    with pytest.raises(httpx.HTTPStatusError):
        step()
    retry = reset()
    assert retry["next"] == crawl_now + 1800 and retry["queue"] == first["queue"]

    async def clear(*args):
        with store.database(path, write=True) as db:
            db.execute("DELETE FROM meta")
        return [], 0

    monkeypatch.setattr(crawl.TMDB, "catalog_page", clear)
    step()
    with store.database(path) as db:
        assert store.get(db, "crawl") is None


def test_complete(tmp_path, monkeypatch, crawl_now):
    started = crawl_now - 120
    path = tmp_path / "test.sqlite"
    with store.database(path, write=True) as db:
        store.put(db, "subscriptions", [8])
        store.put(db, "sync", crawl_now)
        store.put(
            db,
            "crawl",
            {"started": started, "pages": 10, "queue": [["tv", "2020-01-01", "2020-01-03", 2]]},
        )
    monkeypatch.setattr(crawl.TMDB, "catalog_page", AsyncMock(return_value=([], 2)))
    asyncio.run(crawl.step(path, "fake"))
    with store.database(path) as db:
        state = store.get(db, "crawl")
        assert not state["queue"] and state["next"] == started + store.DAY


@pytest.mark.parametrize("removed", [True, False])
def test_cancel_then_concurrent_offer_change(tmp_path, monkeypatch, removed):
    path = tmp_path / "test.sqlite"
    key = "movie-1"
    with store.database(path, write=True) as db:
        store.put(db, "subscriptions", [8])
        store.put(db, "sync", time.time())
    monkeypatch.setattr(crawl.TMDB, "catalog_page", AsyncMock(side_effect=asyncio.CancelledError))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(crawl.step(path, "fake"))
    with store.database(path) as db:
        assert not store.get(db, "crawl")["active"]

    async def details(self, identifier):
        with store.database(path, write=True) as db:
            offers = [{"kind": "free", "provider_id": 8}] if removed else []
            store.save(db, dict(id=key, title="Current", genres=[], offers=offers))
        if removed:
            raise httpx.HTTPStatusError("gone", request=None, response=httpx.Response(404))
        return dict(id=key, title="Stale", offers=[{"kind": "free", "provider_id": 8}])

    monkeypatch.setattr(crawl.TMDB, "catalog_page", AsyncMock(return_value=([key], 2)))
    monkeypatch.setattr(crawl.TMDB, "details", details)
    asyncio.run(crawl.step(path, "fake"))
    with store.database(path) as db:
        item = next(store.library(db))
        assert item["title"] == "Current" and bool(item["offers"]) == removed
