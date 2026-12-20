"""Offline regression tests for leased Smart TV imports and refreshes."""

import asyncio
import sqlite3
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from venom_module_smart_home.smart_tv import jobs, store, streaming


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    path = tmp_path / "tv.db"
    with store.database(path, write=True) as db:
        store.put(db, "subscriptions", [8])
        store.put(db, "providers", [{"id": 8, "name": "Netflix"}])
        store.put(db, "providers_at", time.time())
    client = SimpleNamespace(
        discover=AsyncMock(return_value=[]),
        cache=SimpleNamespace(changed=set()),
        resolve=AsyncMock(),
        details=AsyncMock(),
    )
    monkeypatch.setattr(jobs.TMDB, "__aenter__", AsyncMock(return_value=client))
    monkeypatch.setattr(jobs, "recalculate", lambda *_: None)
    monkeypatch.setattr(streaming, "changes", AsyncMock(return_value=([], set())))
    monkeypatch.setattr(streaming, "supplement", AsyncMock())
    return path, client


def test_progress_extends_owned_lease_only(catalog, monkeypatch):
    path, client = catalog
    now = time.time()
    monkeypatch.setattr(jobs, "time", SimpleNamespace(time=lambda: now))
    client.discover.side_effect = [
        [{"id": f"tv-{n}"} for n in range(40)],
        [{"id": f"tv-{n}"} for n in range(40, 60)],
    ]

    async def details(key):
        nonlocal now
        now += 6
        assert jobs.claim(path, None, scheduled=True) is None
        return {"id": key, "offers": []}

    client.details.side_effect = details
    job = jobs.claim(path, None)
    asyncio.run(jobs.run(path, "test", job))
    with store.database(path, write=True) as db:
        assert db.execute("SELECT count(*) FROM titles").fetchone()[0] == 60
        assert store.get(db, "busy_until") == 0
        store.put(db, "sync", 0)
    # A stalled worker can be replaced. Late progress must not renew its successor's lease.
    expired = jobs.claim(path, None)
    now += 301
    successor = jobs.claim(path, None)
    now += 10
    with pytest.raises(jobs._LeaseLost):
        jobs._renew(path, expired)
    with store.database(path) as db:
        assert store.get(db, "job") == successor and store.get(db, "busy_until") == now + 290


@pytest.mark.parametrize("failure", [asyncio.CancelledError, sqlite3.OperationalError])
def test_interrupted_import_keeps_committed_counts(catalog, failure):
    path, client = catalog
    rows = [{"title": "Test"} for _ in range(20)]
    client.resolve.side_effect = [None] * 10 + [failure()]
    job = jobs.claim(path, rows)
    with pytest.raises(failure):
        asyncio.run(jobs.run(path, "test", job, rows))
    with store.database(path) as db:
        assert store.get(db, "import_result") == dict(
            total=20, matched=0, unmatched=["Test"] * 10, failed=True
        )
        assert store.get(db, "busy_until") == 0


def test_feed_checkpoint_survives_failed_sync_and_partial_response(catalog, monkeypatch):
    path, client = catalog
    last = int(time.time()) - 3 * store.DAY
    with store.database(path, write=True) as db:
        store.put(db, "sync", last)
    client.discover.side_effect = httpx.HTTPError("offline")
    asyncio.run(jobs.run(path, "test", jobs.claim(path, None)))
    with store.database(path) as db:
        assert store.get(db, "sync") == last
        assert store.get(db, "sync_failed") and store.get(db, "sync_retry") > time.time()

    client.discover.side_effect = None
    client.details.return_value = {"id": "tv-1", "offers": [{"provider_id": 8, "kind": "free"}]}
    feed = AsyncMock(side_effect=[streaming.IncompleteFeed(["tv-1"], set()), ([], set())])
    monkeypatch.setattr(streaming, "changes", feed)
    asyncio.run(jobs.run(path, "test", jobs.claim(path, None)))
    assert feed.await_args.args[1] == last
    with store.database(path, write=True) as db:
        assert store.get(db, "sync") > last and not store.get(db, "sync_failed")
        assert store.get(db, "changes_since") == last
        assert db.execute("SELECT id FROM titles").fetchone()[0] == "tv-1"
        store.put(db, "sync", int(time.time()) - store.DAY)
    asyncio.run(jobs.run(path, "test", jobs.claim(path, None)))
    assert feed.await_args.args[1] == last
    with store.database(path) as db:
        assert store.get(db, "changes_since") == store.get(db, "sync")


def test_six_distinct_picks_in_both_sections(tmp_path, monkeypatch):
    path = tmp_path / "tv.db"
    rows = [{"id": f"movie-{n}", "title": str(n), "available": True} for n in range(9)]
    monkeypatch.setattr(jobs, "library", lambda db: rows)
    monkeypatch.delenv("SMART_TV_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("SMART_TV_LLM_MODEL", raising=False)
    fresh = [row["id"] for row in rows[:7]]
    with store.database(path, write=True) as db:
        store.put(db, "revision", "test")
        store.put(db, "premieres", fresh)
    jobs.recalculate(path, "test")
    with store.database(path) as db:
        for section in ("recommendations", "new"):
            picks = store.get(db, section)
            assert len(picks) == len({key for key, _ in picks}) == 6
            if section == "new":
                assert all(key in fresh for key, _ in picks)
