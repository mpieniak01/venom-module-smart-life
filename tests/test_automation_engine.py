from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from venom_module_smart_home.automation_engine import ACTIVE_STATUSES, AutomationEngine, evaluate
from venom_module_smart_home.automation_models import (
    AutomationRule,
    Observation,
    PurifierState,
    RuleMemory,
    RunRecord,
)
from venom_module_smart_home.automation_store import AutomationStore

START = datetime(2026, 12, 14, 14, tzinfo=timezone.utc)


def rpm_rule(**changes):
    fields = {
        "id": "extra_air",
        "name": "Dodatkowa minuta",
        "enabled": True,
        "trigger": {
            "type": "rpm_fall", "device_id": "purifier", "high": 1400, "low": 800,
            "stable_seconds": 2, "max_age_seconds": 10,
        },
        "action": {"type": "purifier_boost", "device_id": "purifier"},
    }
    return AutomationRule.model_validate({**fields, **changes})


def rpm_sample(tick, value, **changes):
    fields = {
        "device_id": "purifier", "capability": "purifier.rpm", "power": True,
        "mode": "auto", "source": "lan", "favorite_level": 5,
    }
    return Observation(
        **{**fields, **changes}, value=value, observed_at=START + timedelta(seconds=tick),
    )


def test_confirmed_auto_transition_is_armed_by_a_rise_and_fires_once():
    rule = rpm_rule()
    memory = RuleMemory()
    reasons = []
    for tick, rpm in enumerate(
        [1800, 1800, 600, 1500, 1505, 1510, 600, 900, 600, 600, 600, 600, 600]
    ):
        observation = rpm_sample(tick, rpm)
        decision, memory = evaluate(rule, observation, memory, now=observation.observed_at)
        reasons.append(decision.reason)
    assert reasons[:3] == ["baseline", "waiting_for_rise", "waiting_for_band"]
    assert reasons[5] == "armed"
    assert reasons[6] == "confirming_low"
    assert reasons[8] == "confirming_low"
    assert reasons[10] == "rpm_fell"
    assert reasons.count("rpm_fell") == 1


def test_stale_duplicate_gaps_and_non_auto_samples_cannot_trigger():
    rule = rpm_rule()
    memory = RuleMemory()
    for tick, rpm in [(0, 400), (1, 1500), (3, 1500)]:
        observation = rpm_sample(tick, rpm)
        decision, memory = evaluate(rule, observation, memory, now=observation.observed_at)
    assert memory.armed
    low = rpm_sample(4, 600)
    decision, unchanged = evaluate(rule, low, memory, now=START + timedelta(seconds=16))
    assert decision.reason == "stale_observation"
    assert unchanged == memory
    duplicate = rpm_sample(3, 600)
    decision, unchanged = evaluate(rule, duplicate, memory, now=duplicate.observed_at)
    assert decision.reason == "duplicate_or_out_of_order"
    assert unchanged == memory
    late = rpm_sample(15, 600)
    decision, reset = evaluate(rule, late, memory, now=late.observed_at)
    assert decision.reason == "baseline"
    assert not reset.armed
    manual = rpm_sample(5, 600, mode="manual")
    decision, reset = evaluate(rule, manual, memory, now=manual.observed_at)
    assert decision.reason == "purifier_not_sampling_in_auto"
    assert not reset.armed


def test_validation_rejects_reversed_thresholds_and_mismatched_target():
    rule = rpm_rule()
    with pytest.raises(ValidationError, match="low RPM threshold"):
        rpm_rule(trigger={**rule.trigger.model_dump(), "low": 1450})
    with pytest.raises(ValidationError, match="same purifier"):
        rpm_rule(action={"type": "purifier_boost", "device_id": "second_purifier"})


class FakeStore:
    def __init__(self):
        self.runs = {}

    async def reserve(self, run):
        if any(
            old.rule_id == run.rule_id and (
                old.trigger_key == run.trigger_key or old.status in ACTIVE_STATUSES
            )
            for old in self.runs.values()
        ):
            return False
        self.runs[run.id] = run
        return True

    async def save(self, run):
        self.runs[run.id] = run

    async def active_runs(self):
        return [run for run in self.runs.values() if run.status in ACTIVE_STATUSES]


class Clock:
    def __init__(self):
        self.now = START

    async def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)


class Gateway:
    def __init__(self, *, auto_switch=True):
        self.state = PurifierState(power=True, mode="auto", level=5)
        self.writes = []
        self.read_offline = False
        self.auto_switch = auto_switch
        self.scene_confirmed = None

    async def read_purifier(self, device_id):
        assert device_id == "purifier"
        if self.read_offline:
            raise OSError("offline")
        return self.state

    async def set_purifier_level(self, device_id, level):
        assert device_id == "purifier"
        self.writes.append(("level", level))
        updated = {"level": level}
        if self.auto_switch:
            updated["mode"] = "manual"
        self.state = self.state.model_copy(update=updated)

    async def set_purifier_mode(self, device_id, mode):
        assert device_id == "purifier"
        self.writes.append(("mode", mode))
        self.state = self.state.model_copy(update={"mode": mode})

    async def run_scene(self, scene_id):
        self.writes.append(("scene", scene_id))
        return self.scene_confirmed


async def feed_cycle(engine, clock, *, start=0, stop=9, rule=None):
    decisions = []
    rule = rule or rpm_rule()
    for tick, speed in enumerate([400, 1500, 1550, 1550, 700, 650, 625, 620, 610]):
        if tick == stop:
            break
        obs = rpm_sample(start + tick, speed)
        clock.now = obs.observed_at
        decisions.append(await engine.observe(rule, obs))
    return decisions


async def run_finished(engine):
    tasks = tuple(engine._tasks.values())
    if tasks:
        await asyncio.wait_for(asyncio.gather(*tasks), 2)


@pytest.mark.parametrize("power, mode", [(True, "manual"), (True, "sleep"), (False, "auto")])
def test_boost_requires_power_and_auto_even_after_a_confirmed_trigger(power, mode):
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        decisions = await feed_cycle(engine, clock)
        assert any(decision.triggered for decision in decisions)
        gateway.state = PurifierState(power=power, mode=mode, level=5)
        await run_finished(engine)
        run, = store.runs.values()
        assert (run.status, run.error) == ("cancelled", "purifier_not_in_auto")
        assert not gateway.writes

    asyncio.run(check())


@pytest.mark.parametrize("auto_switch", [True, False])
def test_one_confirmed_minute_then_favorite_and_auto_are_restored(auto_switch):
    async def check():
        store, gateway, clock = FakeStore(), Gateway(auto_switch=auto_switch), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        decisions = await feed_cycle(engine, clock)
        assert [d.reason for d in decisions].count("rpm_fell") == 1
        await run_finished(engine)
        run = next(iter(store.runs.values()))
        assert run.status == "boosting"
        assert run.confirmed
        assert run.deadline - run.confirmed_at == timedelta(seconds=60)
        assert await engine.recover() == run.deadline
        clock.now = run.deadline - timedelta(milliseconds=1)
        assert await engine.recover() == run.deadline
        assert gateway.state.mode == "manual"
        clock.now = run.deadline
        assert await engine.recover() is None
        assert gateway.writes == (
            [("level", 14)]
            + ([] if auto_switch else [("mode", "manual")])
            + [("mode", "auto"), ("level", 5)]
            + ([("mode", "auto")] if auto_switch else [])
        )
        run = store.runs[run.id]
        assert run.status == "succeeded"
        assert run.restored
        assert gateway.state.mode == "auto"
        assert sum(d.triggered for d in await feed_cycle(engine, clock, start=80)) == 1
        await run_finished(engine)
        clock.now = await engine.recover()
        await engine.recover()
        assert sum(run.status == "succeeded" for run in store.runs.values()) == 2

    asyncio.run(check())


@pytest.mark.parametrize("physical", [True, False])
def test_manual_override_does_not_send_delayed_restore(physical):
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        await feed_cycle(engine, clock)
        await run_finished(engine)
        if physical:
            gateway.state = PurifierState(power=True, mode="sleep", level=10)
            sample = rpm_sample(10, 300, mode="sleep", favorite_level=10)
            clock.now = sample.observed_at
            await engine.observe(rpm_rule(), sample)
        else:
            await engine.cancel_device("purifier")
            await gateway.set_purifier_level("purifier", 10)
        await engine.aclose()
        run = next(iter(store.runs.values()))
        assert run.status == "cancelled"
        assert run.error == ("manual_state_changed" if physical else "manual_control")
        assert ("mode", "auto") not in gateway.writes
        assert gateway.state.level == 10

    asyncio.run(check())


def test_reconnect_resets_rule_memory_and_edit_discards_previous_arming():
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        await feed_cycle(engine, clock, stop=4)
        engine.reset_observations("purifier")
        for tick, speed in ((4, 1500), (5, 650), (6, 600), (7, 580)):
            obs = rpm_sample(tick, speed)
            clock.now = obs.observed_at
            assert not (await engine.observe(rpm_rule(), obs)).triggered
        await feed_cycle(engine, clock, start=10, stop=4)
        rule = rpm_rule(revision=2)
        for tick in (15, 16, 17):
            obs = rpm_sample(tick, 600)
            clock.now = obs.observed_at
            assert not (await engine.observe(rule, obs)).triggered
        assert not store.runs
        assert not gateway.writes

    asyncio.run(check())


def test_startup_recovery_releases_only_observed_boost_and_does_not_replay():
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        old_run = RunRecord(
            id="abandoned", rule_id="extra_air", revision=1, trigger_key="prior",
            status="boosting", device_id="purifier", started_at=START, updated_at=START,
            original_level=5, boost_level=14, reason="rpm_fell", deadline=START,
        )
        await store.reserve(old_run)
        gateway.state = PurifierState(power=True, mode="manual", level=14)
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        gateway.read_offline = True
        await engine.recover()
        assert store.runs["abandoned"].status == "restoring"
        assert not gateway.writes
        gateway.read_offline = False
        await engine.recover()
        await engine.recover()
        assert gateway.writes == [("mode", "auto"), ("level", 5), ("mode", "auto")]
        assert store.runs["abandoned"].status == "cancelled"
        assert store.runs["abandoned"].restored

    asyncio.run(check())


@pytest.mark.parametrize("seconds_left", [40, -5])
def test_restart_resumes_persisted_deadline_and_retries_after_reconnect(tmp_path, seconds_left):
    async def check():
        path = tmp_path / "home.sqlite3"
        disk = AutomationStore(path)
        disk.initialize()
        gateway, clock = Gateway(auto_switch=False), Clock()
        clock.now = START + timedelta(seconds=60 - seconds_left)
        gateway.state = PurifierState(power=True, mode="manual", level=14)
        run = RunRecord(
            id="persisted", rule_id="extra_air", revision=1, trigger_key="prior",
            device_id="purifier", started_at=START, updated_at=START,
            original_level=5, boost_level=14, reason="rpm_fell",
        )
        assert await disk.reserve(run)
        await disk.save(run.model_copy(update={
            "status": "boosting", "confirmed": True, "confirmed_at": START,
            "deadline": START + timedelta(seconds=60),
        }))
        reopened = AutomationStore(path)
        engine = AutomationEngine(
            reopened, gateway, now=lambda: clock.now, sleep=clock.sleep,
            resume_timer=lambda _: True,
        )
        gateway.read_offline = True
        next_deadline = await engine.recover()
        if seconds_left > 0:
            assert (next_deadline - clock.now).total_seconds() == seconds_left
            assert reopened.list_runs()[0].status == "boosting"
            assert gateway.writes == []
            clock.now = next_deadline
            await engine.recover(retry_interrupted=False)
        pending = reopened.list_runs()[0]
        assert pending.status == "restoring"
        assert pending.deadline == START + timedelta(seconds=60)
        assert gateway.writes == []
        gateway.read_offline = False
        assert await engine.recover(retry_interrupted=False) is None
        assert reopened.list_runs()[0].status == "restoring"
        await engine.recover()
        await engine.recover()
        restored = reopened.list_runs()[0]
        assert restored.status == "succeeded"
        assert restored.restored
        assert gateway.writes == [("mode", "auto"), ("level", 5)]
        assert gateway.state.mode == "auto"

    asyncio.run(check())


def test_shared_recovery_returns_the_next_deadline_without_creating_timer_tasks():
    class TwoPurifiers(Gateway):
        def __init__(self):
            super().__init__()
            self.states = {
                device: PurifierState(power=True, mode="manual", level=14)
                for device in ("first", "second")
            }

        async def read_purifier(self, device_id):
            return self.states[device_id]

        async def set_purifier_mode(self, device_id, mode):
            self.states[device_id] = self.states[device_id].model_copy(update={"mode": mode})

        async def set_purifier_level(self, device_id, level):
            self.states[device_id] = self.states[device_id].model_copy(update={"level": level})

    async def check():
        store, gateway, clock = FakeStore(), TwoPurifiers(), Clock()
        engine = AutomationEngine(
            store, gateway, now=lambda: clock.now, resume_timer=lambda _: True,
        )
        for device, duration in (("second", 60), ("first", 30)):
            await store.reserve(RunRecord(
                id=device, rule_id=device, revision=1, trigger_key="prior", device_id=device,
                status="boosting", started_at=START, updated_at=START, confirmed_at=START,
                original_level=5, boost_level=14, reason="rpm_fell",
                deadline=START + timedelta(seconds=duration),
            ))
        current_tasks = asyncio.all_tasks()
        assert await engine.recover() == START + timedelta(seconds=30)
        assert asyncio.all_tasks() == current_tasks
        clock.now = START + timedelta(seconds=30)
        assert await engine.recover(retry_interrupted=False) == START + timedelta(seconds=60)
        assert gateway.states["first"].mode == "auto"
        assert gateway.states["second"].mode == "manual"
        clock.now = START + timedelta(seconds=60)
        assert await engine.recover(retry_interrupted=False) is None
        assert gateway.states["second"].mode == "auto"
        assert all(run.restored for run in store.runs.values())
        assert asyncio.all_tasks() == current_tasks

    asyncio.run(check())


def test_timer_restores_auto_even_if_favorite_level_write_fails():
    class LevelUnavailable(Gateway):
        async def set_purifier_level(self, device_id, level):
            if level == 5:
                raise TimeoutError
            await super().set_purifier_level(device_id, level)

    async def check():
        store, gateway, clock = FakeStore(), LevelUnavailable(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        await feed_cycle(engine, clock)
        await run_finished(engine)
        clock.now = await engine.recover()
        await engine.recover()
        run, = store.runs.values()
        assert gateway.state.mode == "auto"
        assert gateway.state.level == 14
        assert run.status == "restoring"
        assert run.error == "restore_level_unconfirmed"

    asyncio.run(check())


def test_scene_state_change_reports_accepted_without_inventing_confirmation():
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        rule = AutomationRule.model_validate({
            "id": "light_changed", "name": "Światła", "enabled": True,
            "trigger": {
                "type": "state_change", "device_id": "light.lamp", "capability": "power",
                "from_value": False, "to": True,
            },
            "action": {"type": "scene", "scene_id": "_reading"},
        })
        for tick, power in enumerate((True, False, True, True)):
            clock.now = START + timedelta(seconds=tick)
            sample = Observation(
                device_id="light.lamp", capability="power", value=power, observed_at=clock.now,
            )
            decision = await engine.observe(rule, sample)
            assert decision.triggered is (tick == 2)
        await run_finished(engine)
        run, = store.runs.values()
        assert run.status == "succeeded"
        assert run.confirmed is None
        assert gateway.writes == [("scene", "_reading")]

    asyncio.run(check())



def test_manual_control_serializes_rule_observations_until_command_returns():
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        await feed_cycle(engine, clock)
        await run_finished(engine)
        async with engine.manual_control("purifier"):
            sample = rpm_sample(12, 550, favorite_level=10)
            clock.now = sample.observed_at
            later = asyncio.create_task(engine.observe(rpm_rule(), sample))
            await asyncio.sleep(0)
            assert not later.done()
            await gateway.set_purifier_level("purifier", 10)
        assert not (await later).triggered
        assert gateway.writes == [("level", 14), ("level", 10)]
        await engine.aclose()

    asyncio.run(check())


def test_ambiguous_boost_write_is_confirmed_by_read_without_duplicate_command():
    class AmbiguousGateway(Gateway):
        async def set_purifier_level(self, device_id, level):
            await super().set_purifier_level(device_id, level)
            if level == 14:
                raise TimeoutError

    async def check():
        store, gateway, clock = FakeStore(), AmbiguousGateway(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        await feed_cycle(engine, clock)
        await run_finished(engine)
        assert gateway.writes == [("level", 14)]
        clock.now = await engine.recover()
        await engine.recover()
        assert gateway.writes == [("level", 14), ("mode", "auto"), ("level", 5), ("mode", "auto")]

    asyncio.run(check())


def test_recovery_with_another_favorite_level_does_not_override_physical_control():
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        old_run = RunRecord(
            id="abandoned", rule_id="extra_air", revision=1, trigger_key="prior",
            status="applying", device_id="purifier", started_at=START, updated_at=START,
            original_level=5, boost_level=14, reason="rpm_fell", deadline=START,
        )
        await store.reserve(old_run)
        gateway.state = PurifierState(power=True, mode="manual", level=5)
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        await engine.recover()
        assert gateway.writes == []
        assert store.runs["abandoned"].status == "cancelled"

    asyncio.run(check())


@pytest.mark.parametrize("physical_override", [False, True])
def test_stop_rule_releases_only_an_owned_boost(physical_override):
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        rule = rpm_rule()
        await feed_cycle(engine, clock, rule=rule)
        await run_finished(engine)
        if physical_override:
            gateway.state = PurifierState(power=True, mode="manual", level=10)
        await engine.stop_rule(rule.id)

        run, = store.runs.values()
        assert run.status == "cancelled"
        if physical_override:
            assert run.error == "manual_state_changed"
            assert gateway.writes == [("level", 14)]
            assert gateway.state.level == 10
        else:
            assert run.restored
            assert gateway.writes == [
                ("level", 14), ("mode", "auto"), ("level", 5), ("mode", "auto"),
            ]
        await engine.aclose()

    asyncio.run(check())


def test_stop_rule_resets_an_armed_baseline():
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        rule = rpm_rule()
        decisions = await feed_cycle(engine, clock, stop=4, rule=rule)
        assert decisions[-1].reason == "armed"
        await engine.stop_rule(rule.id)
        for tick in range(4, 8):
            sample = rpm_sample(tick, 600)
            clock.now = sample.observed_at
            assert not (await engine.observe(rule, sample)).triggered
        assert not store.runs

    asyncio.run(check())


@pytest.mark.parametrize("operation", ["stop", "manual_unconfirmed", "manual_error"])
def test_failed_release_is_persisted_and_recovered_without_restarting_boost(operation):
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        rule = rpm_rule()
        await feed_cycle(engine, clock, rule=rule)
        await run_finished(engine)
        gateway.read_offline = True
        if operation == "stop":
            await engine.stop_rule(rule.id)
        elif operation == "manual_unconfirmed":
            async with engine.manual_control("purifier") as confirm_manual:
                confirm_manual(False)
        else:
            with pytest.raises(TimeoutError):
                async with engine.manual_control("purifier"):
                    raise TimeoutError

        run, = store.runs.values()
        assert run.status == "restoring"
        assert run.error == "restore_unavailable"
        assert gateway.writes == [("level", 14)]
        await engine.aclose()
        gateway.read_offline = False
        restarted = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        await restarted.recover()
        await restarted.recover()
        assert store.runs[run.id].restored
        assert gateway.writes == [("level", 14), ("mode", "auto"), ("level", 5), ("mode", "auto")]

    asyncio.run(check())


def test_unconfirmed_manual_command_preserves_new_observed_settings():
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        engine = AutomationEngine(store, gateway, now=lambda: clock.now, sleep=clock.sleep)
        await feed_cycle(engine, clock)
        await run_finished(engine)
        async with engine.manual_control("purifier") as confirm_manual:
            await gateway.set_purifier_level("purifier", 10)
            confirm_manual(False)
        assert gateway.state.level == 10
        assert gateway.writes == [("level", 14), ("level", 10)]
        run, = store.runs.values()
        assert run.error == "manual_state_changed"
        await engine.aclose()

    asyncio.run(check())


def test_stop_rule_cancels_scene_waiting_to_begin():
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        started = asyncio.Event()
        allowed = asyncio.Event()

        async def allow_start(rule):
            started.set()
            await allowed.wait()
            return True

        engine = AutomationEngine(
            store, gateway, now=lambda: clock.now, sleep=clock.sleep, allow_start=allow_start,
        )
        rule = AutomationRule.model_validate({
            "id": "lights", "name": "Lights", "enabled": True,
            "trigger": {
                "type": "state_change", "device_id": "light.lamp", "capability": "power",
                "from_value": False, "to": True,
            },
            "action": {"type": "scene", "scene_id": "reading"},
        })
        for tick, power in enumerate((False, True)):
            clock.now = START + timedelta(seconds=tick)
            await engine.observe(rule, Observation(
                device_id="light.lamp", capability="power", value=power, observed_at=clock.now,
            ))
        await asyncio.wait_for(started.wait(), 2)
        await asyncio.wait_for(engine.stop_rule(rule.id), 2)
        assert not allowed.is_set()
        assert not gateway.writes
        run, = store.runs.values()
        assert run.status == "cancelled"
        assert run.error == "rule_stopped"
        await engine.aclose()

    asyncio.run(check())


def test_device_guard_preserves_manual_takeover_in_another_engine():
    async def check():
        store, gateway, clock = FakeStore(), Gateway(), Clock()
        locks = {}

        def device_guard(device_id):
            return locks.setdefault(device_id, asyncio.Lock())

        def new_engine():
            return AutomationEngine(
                store, gateway, now=lambda: clock.now, sleep=clock.sleep,
                device_guard=device_guard,
            )

        leader = new_engine()
        await feed_cycle(leader, clock)
        await run_finished(leader)

        observer = new_engine()
        sample = rpm_sample(10, 700, mode="manual", favorite_level=14)
        clock.now = sample.observed_at
        assert (await observer.observe(rpm_rule(), sample)).reason == "device_run_active"
        await observer.aclose()
        assert gateway.writes == [("level", 14)]

        follower = new_engine()
        clock.now = await leader.recover()
        async with follower.manual_control("purifier") as confirm_manual:
            recovery = asyncio.create_task(leader.recover())
            await asyncio.sleep(0)
            assert not recovery.done()
            assert gateway.writes == [("level", 14)]
            await gateway.set_purifier_level("purifier", 10)
            confirm_manual(True)

        assert await recovery is None
        await follower.aclose()
        await leader.aclose()
        run, = store.runs.values()
        assert run.status == "cancelled"
        assert run.error == "manual_control"
        assert gateway.writes == [("level", 14), ("level", 10)]
        assert gateway.state.mode == "manual"
        assert gateway.state.level == 10

    asyncio.run(check())
