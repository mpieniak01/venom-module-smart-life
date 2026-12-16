import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from venom_module_smart_home.smart_tv import store, tmdb


def test_daily_history_warsaw_and_retention(tmp_path, monkeypatch):
    day = datetime(2026, 3, 30, tzinfo=ZoneInfo("Europe/Warsaw"))
    monkeypatch.setattr(store, "today", lambda: day)
    path = tmp_path / "tv.db"
    assert len(store.statistics(path)["history"]) == 30
    with store.database(path, write=True) as db:
        for i, seconds in enumerate((0, -1, -23 * 3600, -23 * 3600 - 1, -31 * 86400)):
            db.execute(
                "INSERT INTO titles VALUES(?,?,?,?)",
                (f"tv-{i}", "{}", 0, int(day.timestamp()) + seconds),
            )
        store.put(db, "tmdb_usage", {"2026-03-29": 8})
    store.record_error(path, 429)
    store.record_error(path, 502)
    history = store.statistics(path)["history"]
    assert history[0]["date"] == "2026-03-01"
    assert [item["added"] for item in history[-3:]] == [1, 2, 1]
    assert sum(item["added"] for item in history) == 4
    assert history[-2]["requests"] == 8
    assert history[-1]["errors"] == 2 and history[-1]["limited"] == 1


def test_count_network_failure_once(tmp_path, monkeypatch):
    day = store.today()
    monkeypatch.setattr(store, "today", lambda: day)
    path = tmp_path / "tv.db"
    api = tmdb.TMDB("fake")
    api.usage_path = path

    def offline(request):
        raise httpx.ConnectError("offline")

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(offline)) as client:
            with pytest.raises(httpx.ConnectError):
                await api._fetch(client, "search/multi", {})

    asyncio.run(check())
    stats = store.statistics(path)["history"][-1]
    assert stats["requests"] == stats["errors"] == 1
    assert stats["limited"] == 0
