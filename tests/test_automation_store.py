import sqlite3
from asyncio import gather, run
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from venom_module_smart_home.automation_models import RunRecord
from venom_module_smart_home.automation_store import (
    AutomationStore,
    RuleConflict,
    RuleNotFound,
    RunConflict,
    StoredRule,
    automation_leader,
)

NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)


def record(run_id, rule_id, trigger_key, device_id=None, started_at=NOW):
    return RunRecord(
        id=run_id,
        rule_id=rule_id,
        revision=1,
        trigger_key=trigger_key,
        device_id=device_id,
        started_at=started_at,
        updated_at=started_at,
        reason="test_trigger",
    )


def test_initialize_preserves_scene_schema_and_rule_revisions(tmp_path):
    path = tmp_path / "home.sqlite3"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA user_version = 1")
    store = AutomationStore(path)
    store.initialize()
    store.initialize()
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1

    first = store.create("boost", {"name": "Kuchnia", "enabled": False})
    second = store.create("morning", {"name": "Poranek", "enabled": True})
    assert store.list() == [first, second]
    with pytest.raises(RuleConflict):
        store.create("boost", {"name": "Inna"})
    edited = store.update("boost", 1, {"name": "Oczyszczacz", "enabled": False})
    assert edited == StoredRule("boost", 2, {"name": "Oczyszczacz", "enabled": False})
    with pytest.raises(RuleConflict):
        store.delete("boost", 1)
    store.delete("boost", 2)
    assert store.get("boost") is None
    with pytest.raises(RuleNotFound):
        store.delete("boost", 2)
    recreated = store.create("boost", {"name": "Kuchnia", "enabled": False})
    assert store.list() == [second, recreated]
    with pytest.raises(RuleConflict):
        store.update("boost", edited.revision, {"name": "Stara wersja"})


def test_run_reservations_deduplicate_and_serialize_device_and_rule(tmp_path):
    store = AutomationStore(tmp_path / "home.sqlite3")
    store.initialize()

    async def exercise():
        first = record("first", "boost", "t1", "purifier")
        duplicate = record("duplicate", "boost", "t1", "purifier")
        another_rule = record("other", "other_rule", "t2", "purifier")
        another_device = record("same-rule", "boost", "t3", "bedroom")
        results = await gather(store.reserve(first), store.reserve(duplicate))
        assert sorted(results) == [False, True]
        claimed = first if results[0] else duplicate
        assert await store.active_runs() == [claimed]
        assert not await store.reserve(another_rule)
        assert not await store.reserve(another_device)

        with pytest.raises(RunConflict):
            await store.save(claimed.model_copy(update={"revision": 2}))
        finished = claimed.model_copy(update={"status": "succeeded", "confirmed": True})
        await store.save(finished)
        await store.save(finished)
        with pytest.raises(RunConflict):
            await store.save(claimed)
        assert not await store.reserve(record("new-id", "boost", "t1", "purifier"))
        assert await store.reserve(another_rule)
        assert await store.reserve(another_device)
        assert {row.id for row in await store.active_runs()} == {"other", "same-rule"}
        assert store.list_runs(1, rule_id="boost") == [another_device]

    run(exercise())


def test_history_prunes_old_completed_runs_and_keeps_recovery_records(tmp_path):
    path = tmp_path / "home.sqlite3"
    store = AutomationStore(path)
    store.initialize()

    async def exercise():
        old = NOW - timedelta(days=31)
        pending = record("pending", "recover", "old", "purifier", started_at=old)
        complete = record("complete", "old", "old", started_at=old)
        recent = record("recent", "new", "new")
        for item in (pending, complete, recent):
            assert await store.reserve(item)
        await store.save(complete.model_copy(update={"status": "failed"}))
        await store.save(recent.model_copy(update={"status": "succeeded"}))
        reopened = AutomationStore(path)
        assert await reopened.active_runs() == [pending]
        assert [row.id for row in reopened.list_runs()] == ["recent", "pending"]
        assert reopened.list_runs(rule_id="old") == []
        with pytest.raises(ValueError):
            reopened.list_runs(0)

    run(exercise())


def test_runner_lock_keeps_database_available_and_releases_on_exit(tmp_path):
    path = tmp_path / "home.sqlite3"
    store = AutomationStore(path)
    store.initialize()
    with automation_leader(path) as first:
        assert first
        with automation_leader(path) as second:
            assert not second
        assert store.create("rule", {"name": "Reguła"}).revision == 1
    with automation_leader(path) as next_runner:
        assert next_runner
