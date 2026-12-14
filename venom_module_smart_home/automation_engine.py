"""Evaluate automation rules and coordinate bounded device operations."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Protocol
from uuid import uuid4

from .automation_models import (
    ACTIVE_STATUSES as ACTIVE_STATUSES,
)
from .automation_models import (
    AutomationRule,
    Decision,
    Mode,
    Observation,
    PurifierBoost,
    PurifierState,
    RpmFall,
    RuleMemory,
    RunRecord,
    RunStatus,
    Scalar,
    SceneAction,
)

logger = logging.getLogger(__name__)
_CONFIRM_RETRIES = (0.25, 0.5, 1.0)


class AutomationStore(Protocol):
    async def reserve(self, run: RunRecord) -> bool: ...
    async def save(self, run: RunRecord) -> None: ...
    async def active_runs(self) -> list[RunRecord]: ...


class AutomationGateway(Protocol):
    async def run_scene(self, scene_id: str) -> bool | None: ...
    async def read_purifier(self, device_id: str) -> PurifierState: ...
    async def set_purifier_level(self, device_id: str, level: int) -> None: ...
    async def set_purifier_mode(self, device_id: str, mode: Mode) -> None: ...


def _same_value(lhs: Scalar | None, rhs: Scalar | None) -> bool:
    return lhs == rhs and isinstance(lhs, bool) == isinstance(rhs, bool)


def _observe_rpm(
    trigger: RpmFall, observation: Observation, memory: RuleMemory,
) -> tuple[str, RuleMemory]:
    rpm = observation.value
    observed_at = observation.observed_at
    if (
        isinstance(rpm, bool) or not isinstance(rpm, (int, float)) or not 0 <= rpm <= 20000
        or observation.power is not True or observation.mode != "auto"
    ):
        return "purifier_not_sampling_in_auto", RuleMemory(observed_at=observed_at)

    sample = replace(memory, observed_at=observed_at, value=rpm)
    if memory.value is None:
        return "baseline", sample
    if rpm >= trigger.high:
        high_since = memory.high_since
        if high_since is None and memory.value < trigger.high:
            high_since = observed_at
        if high_since is None:
            return "waiting_for_rise", sample
        armed = memory.armed or (observed_at - high_since).total_seconds() >= (
            trigger.stable_seconds
        )
        return ("armed" if armed else "confirming_high"), replace(
            sample, high_since=high_since, low_since=None, armed=armed,
        )
    if memory.armed and rpm <= trigger.low:
        low_since = memory.low_since or observed_at
        if (observed_at - low_since).total_seconds() >= trigger.stable_seconds:
            return "rpm_fell", RuleMemory(observed_at=observed_at, value=rpm)
        return "confirming_low", replace(sample, high_since=None, low_since=low_since)
    return "waiting_for_band", replace(sample, high_since=None, low_since=None)


def evaluate(
    rule: AutomationRule, observation: Observation, memory: RuleMemory, *, now: datetime,
) -> tuple[Decision, RuleMemory]:
    """Evaluate one observation against the rule's current baseline."""
    trigger = rule.trigger
    capability = "purifier.rpm" if isinstance(trigger, RpmFall) else trigger.capability
    if observation.device_id != trigger.device_id or observation.capability != capability:
        return Decision(reason="different_source"), memory
    age_seconds = (now - observation.observed_at).total_seconds()
    details = {
        "observed_at": observation.observed_at,
        "age_seconds": round(age_seconds, 3),
        "source": observation.source,
    }
    if not rule.enabled:
        return Decision(reason="disabled", **details), RuleMemory()
    if not -2 <= age_seconds <= trigger.max_age_seconds:
        return Decision(reason="stale_observation", **details), memory
    if memory.observed_at is not None and observation.observed_at <= memory.observed_at:
        return Decision(reason="duplicate_or_out_of_order", **details), memory
    if not observation.available or observation.value is None:
        return Decision(reason="unavailable", **details), RuleMemory(
            observed_at=observation.observed_at,
        )
    if memory.observed_at is not None and (
        observation.observed_at - memory.observed_at
    ).total_seconds() > trigger.max_age_seconds:
        memory = RuleMemory()

    if isinstance(trigger, RpmFall):
        reason, updated = _observe_rpm(trigger, observation, memory)
        return Decision(triggered=reason == "rpm_fell", reason=reason, **details), updated

    updated = RuleMemory(observed_at=observation.observed_at, value=observation.value)
    if memory.value is None:
        return Decision(reason="baseline", **details), updated
    changed = (
        not _same_value(memory.value, observation.value)
        and _same_value(observation.value, trigger.to)
        and (trigger.from_value is None or _same_value(memory.value, trigger.from_value))
    )
    reason = "state_changed" if changed else "no_matching_transition"
    return Decision(triggered=changed, reason=reason, **details), updated


class AutomationEngine:
    def __init__(
        self,
        store: AutomationStore,
        gateway: AutomationGateway,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        allow_start: Callable[[AutomationRule], Awaitable[bool]] | None = None,
        device_guard: Callable[[str], AbstractAsyncContextManager[None]] | None = None,
        resume_timer: Callable[[RunRecord], bool] | None = None,
    ) -> None:
        self.store = store
        self.gateway = gateway
        self._now = now
        self._sleep = sleep
        self._allow_start = allow_start
        self._device_guard = device_guard
        self._resume_timer = resume_timer
        self._history: dict[str, tuple[int, str, RuleMemory]] = {}
        self._device_locks: dict[str, asyncio.Lock] = {}
        self._device_runs: dict[str, RunRecord] = {}
        self._started_device_runs: set[str] = set()
        self._tasks: dict[str, asyncio.Task] = {}
        self.action_finished = asyncio.Event()
        self._scenes_in_flight: set[str] = set()
        self._scene_schedule_locks: dict[str, asyncio.Lock] = {}
        self._rule_generations: dict[str, int] = {}
        self._rule_stops: dict[str, asyncio.Task] = {}
        self._closing = False

    @asynccontextmanager
    async def _device_section(self, device_id: str) -> AsyncIterator[None]:
        async with self._device_locks.setdefault(device_id, asyncio.Lock()):
            if self._device_guard is None:
                yield
            else:
                async with self._device_guard(device_id):
                    await self._refresh_device_run(device_id)
                    yield

    async def _refresh_device_run(self, device_id: str) -> RunRecord | None:
        previous = self._device_runs.get(device_id)
        current = next(
            (run for run in await self.store.active_runs() if run.device_id == device_id),
            None,
        )
        if previous != current:
            self.reset_observations(device_id)
            if previous is not None:
                self._cancel_task(previous.id)
                if current is None or previous.id != current.id:
                    self._started_device_runs.discard(previous.id)
        if current is None:
            self._device_runs.pop(device_id, None)
        else:
            self._device_runs[device_id] = current
        return current

    def _cancel_task(self, run_id: str) -> None:
        task = self._tasks.get(run_id)
        if task is not None and task is not asyncio.current_task():
            task.cancel()

    def reset_observations(self, device_id: str | None = None) -> None:
        self._history = {
            key: row for key, row in self._history.items()
            if device_id is not None and row[1] != device_id
        }

    def _evaluate(self, rule: AutomationRule, observation: Observation) -> Decision:
        previous = self._history.get(rule.id)
        memory = previous[2] if previous and previous[0] == rule.revision else RuleMemory()
        decision, updated = evaluate(rule, observation, memory, now=self._now())
        self._history[rule.id] = (rule.revision, rule.trigger.device_id, updated)
        return decision

    async def observe(self, rule: AutomationRule, observation: Observation) -> Decision:
        if self._closing:
            return Decision(reason="engine_stopped")
        generation = self._rule_generations.get(rule.id, 0)
        if rule.id in self._rule_stops:
            return Decision(reason="rule_stopped")
        if isinstance(rule.action, PurifierBoost):
            device_id = rule.action.device_id
            async with self._device_section(device_id):
                if not self._may_schedule(rule.id, generation):
                    return Decision(reason="rule_stopped")
                current = self._device_runs.get(device_id)
                if self._physical_override(current, observation):
                    await self._cancel_locked(device_id, "manual_state_changed")
                elif current is not None:
                    return Decision(reason="device_run_active")
                return await self._schedule(rule, observation, generation)
        async with self._scene_schedule_locks.setdefault(rule.id, asyncio.Lock()):
            return await self._schedule(rule, observation, generation)

    def _may_schedule(self, rule_id: str, generation: int) -> bool:
        return (
            not self._closing and rule_id not in self._rule_stops
            and self._rule_generations.get(rule_id, 0) == generation
        )

    async def _schedule(
        self, rule: AutomationRule, observation: Observation, generation: int,
    ) -> Decision:
        if not self._may_schedule(rule.id, generation):
            return Decision(reason="rule_stopped")
        decision = self._evaluate(rule, observation)
        if not decision.triggered:
            return decision
        action = rule.action
        now = self._now()
        run = RunRecord(
            id=uuid4().hex,
            rule_id=rule.id,
            revision=rule.revision,
            trigger_key=observation.observed_at.isoformat(),
            device_id=action.device_id if isinstance(action, PurifierBoost) else None,
            started_at=now,
            updated_at=now,
            boost_level=action.level if isinstance(action, PurifierBoost) else None,
            reason=decision.reason,
            source=decision.source,
            observation_age_seconds=decision.age_seconds,
        )
        if not await self.store.reserve(run):
            return decision.model_copy(update={"triggered": False, "reason": "already_reserved"})
        if not self._may_schedule(rule.id, generation):
            await self._finish(run, "cancelled", "rule_stopped")
            return decision.model_copy(update={"triggered": False, "reason": "rule_stopped"})
        if run.device_id is not None:
            self._device_runs[run.device_id] = run
            self._started_device_runs.add(run.id)
        task = asyncio.create_task(self._execute(run, rule), name=f"smart-home-{run.id}")
        self._tasks[run.id] = task
        task.add_done_callback(lambda completed: self._task_done(run.id, completed))
        return decision.model_copy(update={"run_id": run.id})

    def _task_done(self, run_id: str, task: asyncio.Task) -> None:
        if self._tasks.get(run_id) is task:
            self._tasks.pop(run_id, None)
        self.action_finished.set()
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.error("Smart Home automation run %s failed: %s", run_id, type(error).__name__)

    async def _persist(self, run: RunRecord, **fields) -> RunRecord:
        updated = run.model_copy(update={"updated_at": self._now(), **fields})
        await self.store.save(updated)
        if updated.device_id is not None:
            if updated.status in ACTIVE_STATUSES:
                self._device_runs[updated.device_id] = updated
            else:
                self._device_runs.pop(updated.device_id, None)
                self._started_device_runs.discard(updated.id)
                self.reset_observations(updated.device_id)
        return updated

    async def _finish(
        self, run: RunRecord, status: RunStatus, error: str | None = None,
        *, confirmed: bool | None = None,
    ) -> None:
        await self._persist(
            run, status=status, error=error,
            confirmed=run.confirmed if confirmed is None else confirmed,
        )

    async def _execute(self, run: RunRecord, rule: AutomationRule) -> None:
        if run.device_id is None:
            await self._execute_scene(run, rule)
            return
        async with self._device_section(run.device_id):
            current = self._device_runs.get(run.device_id)
            if current is None or current.id != run.id or current.status != "pending":
                return
            await self._apply_boost(current, rule)

    def _can_start(self, rule: AutomationRule, run: RunRecord) -> bool:
        elapsed = (self._now() - run.started_at).total_seconds()
        return (
            not self._closing and rule.id not in self._rule_stops
            and elapsed + (run.observation_age_seconds or 0) <= rule.trigger.max_age_seconds
        )

    async def _allowed(self, rule: AutomationRule, run: RunRecord) -> bool:
        return (
            self._can_start(rule, run)
            and (self._allow_start is None or await self._allow_start(rule))
            and self._can_start(rule, run)
        )

    async def _execute_scene(self, run: RunRecord, rule: AutomationRule) -> None:
        try:
            await self._run_scene(run, rule)
        finally:
            self._scenes_in_flight.discard(run.id)

    async def _run_scene(self, run: RunRecord, rule: AutomationRule) -> None:
        action = rule.action
        try:
            allowed = isinstance(action, SceneAction) and await self._allowed(rule, run)
        except Exception:
            self._scenes_in_flight.add(run.id)
            await self._finish(run, "failed", "scene_action_failed")
            return
        self._scenes_in_flight.add(run.id)
        if not allowed:
            reason = "rule_stopped" if rule.id in self._rule_stops else "rule_unavailable"
            await self._finish(run, "cancelled", reason)
            return
        try:
            confirmed = await self.gateway.run_scene(action.scene_id)
        except Exception:
            await self._finish(run, "failed", "scene_action_failed")
            return
        if confirmed is False:
            await self._finish(run, "failed", "scene_state_unconfirmed", confirmed=False)
        else:
            await self._finish(run, "succeeded", confirmed=confirmed)

    async def _apply_boost(self, run: RunRecord, rule: AutomationRule) -> None:
        action, device_id, level = rule.action, run.device_id, run.boost_level
        try:
            if (
                not isinstance(action, PurifierBoost) or device_id is None or level is None
                or not await self._allowed(rule, run)
            ):
                await self._finish(run, "cancelled", "rule_unavailable")
                return
            initial = await self.gateway.read_purifier(device_id)
            if not await self._allowed(rule, run):
                await self._finish(run, "cancelled", "rule_unavailable")
                return
        except Exception:
            await self._finish(run, "failed", "purifier_unavailable")
            return
        if not initial.power or initial.mode != "auto":
            await self._finish(run, "cancelled", "purifier_not_in_auto")
            return

        duration = action.duration_seconds
        run = await self._persist(
            run, status="applying", original_level=initial.level,
            deadline=self._now() + timedelta(seconds=duration),
        )
        if not self._can_start(rule, run):
            reason = "rule_stopped" if rule.id in self._rule_stops else "rule_unavailable"
            await self._finish(run, "cancelled", reason)
            return
        level_write_accepted = await self._command(
            self.gateway.set_purifier_level(device_id, level),
        )
        try:
            observed = await self._confirm(
                device_id,
                lambda state: state.power and state.level == level and state.mode != "sleep",
            )
            if (
                level_write_accepted and observed.power and observed.mode == "auto"
                and observed.level == level
            ):
                await self._command(self.gateway.set_purifier_mode(device_id, "manual"))
                observed = await self._confirm(
                    device_id, lambda state: self._is_boosting(run, state),
                )
        except Exception:
            await self._persist(run, status="restoring", error="boost_state_unknown")
            return

        if not self._is_boosting(run, observed):
            if observed.power and observed.mode == "auto" and observed.level == level:
                await self._restore(run, interrupted=True)
            else:
                await self._finish(run, "cancelled", "boost_not_confirmed", confirmed=False)
            return
        confirmed_at = self._now()
        await self._persist(
            run, status="boosting", confirmed=True, confirmed_at=confirmed_at,
            deadline=confirmed_at + timedelta(seconds=duration),
        )

    @staticmethod
    async def _command(command: Awaitable[None]) -> bool:
        try:
            await command
        except Exception:
            return False
        return True

    async def _confirm(
        self, device_id: str, predicate: Callable[[PurifierState], bool],
    ) -> PurifierState:
        current = await self.gateway.read_purifier(device_id)
        for delay in _CONFIRM_RETRIES:
            if predicate(current):
                break
            await self._sleep(delay)
            current = await self.gateway.read_purifier(device_id)
        return current

    @staticmethod
    def _is_boosting(run: RunRecord, current: PurifierState) -> bool:
        return current.power and current.mode == "manual" and current.level == run.boost_level

    def _physical_override(self, run: RunRecord | None, observation: Observation) -> bool:
        if run is None or run.status != "boosting" or run.confirmed_at is None:
            return False
        age = (self._now() - observation.observed_at).total_seconds()
        return (
            observation.device_id == run.device_id and observation.capability == "purifier.rpm"
            and observation.available and -2 <= age <= 20
            and observation.observed_at > run.confirmed_at
            and (
                observation.power is False
                or observation.mode not in {None, "manual"}
                or observation.favorite_level not in {None, run.boost_level}
            )
        )

    async def _restored(self, run: RunRecord, *, interrupted: bool) -> None:
        await self._persist(
            run, status="cancelled" if interrupted else "succeeded",
            error="interrupted_boost_restored" if interrupted else None,
            restored=True,
        )

    @staticmethod
    def _owns_restore_state(run: RunRecord, state: PurifierState) -> bool:
        return state.power and state.mode != "sleep" and (
            state.level == run.boost_level or (
                state.level == run.original_level
                and (state.mode == "auto" or run.restore_level_requested)
            )
        )

    async def _request_auto(self, device_id: str) -> PurifierState:
        await self._command(self.gateway.set_purifier_mode(device_id, "auto"))
        return await self._confirm(device_id, lambda state: state.mode == "auto")

    async def _restore(self, run: RunRecord, *, interrupted: bool = False) -> None:
        device_id, original_level = run.device_id, run.original_level
        if device_id is None or original_level is None:
            await self._finish(run, "failed", "interrupted_before_confirmation")
            return
        if run.restore_interrupted is None:
            run = await self._persist(run, status="restoring", restore_interrupted=interrupted)
        try:
            current = await self.gateway.read_purifier(device_id)
            if not self._owns_restore_state(run, current):
                await self._finish(run, "cancelled", "manual_state_changed")
                return
            if current.mode == "manual":
                current = await self._request_auto(device_id)
            if current.mode == "auto" and self._owns_restore_state(run, current):
                if current.level != original_level:
                    run = await self._persist(run, restore_level_requested=True)
                    await self._command(self.gateway.set_purifier_level(device_id, original_level))
                    current = await self._confirm(
                        device_id, lambda state: state.level == original_level,
                    )
                    # Some devices switch to Manual when their favorite level is written.
                    if current.mode == "manual" and self._owns_restore_state(run, current):
                        current = await self._request_auto(device_id)
        except Exception:
            await self._persist(run, error="restore_unavailable")
            return
        if not self._owns_restore_state(run, current):
            await self._finish(run, "cancelled", "manual_state_changed")
        elif current.mode != "auto":
            await self._persist(run, error="restore_auto_unconfirmed")
        elif current.level != original_level:
            await self._persist(run, error="restore_level_unconfirmed")
        else:
            await self._restored(run, interrupted=bool(run.restore_interrupted))

    async def stop_rule(self, rule_id: str) -> None:
        """Invalidate a rule's queued work and release any device state it still owns."""
        task = self._rule_stops.get(rule_id)
        if task is None:
            self._history.pop(rule_id, None)
            self._rule_generations[rule_id] = self._rule_generations.get(rule_id, 0) + 1
            task = asyncio.create_task(self._stop_rule(rule_id), name=f"smart-home-stop-{rule_id}")
            self._rule_stops[rule_id] = task
        await asyncio.shield(task)

    async def _stop_rule(self, rule_id: str) -> None:
        try:
            async with self._scene_schedule_locks.setdefault(rule_id, asyncio.Lock()):
                active_runs = await self.store.active_runs()
            for run in active_runs:
                if run.rule_id != rule_id:
                    continue
                if run.device_id is None:
                    await self._stop_scene_run(run)
                else:
                    await self._stop_purifier_run(run)
        finally:
            self._rule_stops.pop(rule_id, None)

    async def _stop_scene_run(self, run: RunRecord) -> None:
        task = self._tasks.get(run.id)
        if task is not None and run.id in self._scenes_in_flight:
            await asyncio.gather(task, return_exceptions=True)
            return
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if any(active.id == run.id for active in await self.store.active_runs()):
            await self._finish(run, "cancelled", "rule_stopped")

    async def _stop_purifier_run(self, run: RunRecord) -> None:
        device_id = run.device_id
        if device_id is None:
            return
        async with self._device_section(device_id):
            current = await self._latest_device_run(device_id)
            if current is not None and current.id == run.id:
                await self._release_locked(current, "rule_stopped")

    async def _release_locked(self, run: RunRecord, reason: str) -> None:
        self._cancel_task(run.id)
        if run.original_level is None:
            await self._finish(run, "cancelled", reason)
        else:
            await self._restore(run, interrupted=True)

    async def _cancel_locked(self, device_id: str, reason: str) -> None:
        self.reset_observations(device_id)
        run = self._device_runs.get(device_id)
        if run is not None:
            self._cancel_task(run.id)
            await self._finish(run, "cancelled", reason)

    async def _latest_device_run(self, device_id: str) -> RunRecord | None:
        if self._device_guard is None:
            return await self._refresh_device_run(device_id)
        return self._device_runs.get(device_id)

    @asynccontextmanager
    async def manual_control(self, device_id: str) -> AsyncIterator[Callable[[bool | None], None]]:
        """Hold the device lock until the operator's command outcome is known."""
        async with self._device_section(device_id):
            if device_id not in self._device_runs:
                await self._latest_device_run(device_id)
            self.reset_observations(device_id)
            confirmed: bool | None = None

            def confirm_manual(result: bool | None) -> None:
                nonlocal confirmed
                confirmed = result

            try:
                yield confirm_manual
            except (Exception, asyncio.CancelledError):
                await self._unconfirmed_manual_control(device_id)
                raise
            if confirmed is False:
                await self._unconfirmed_manual_control(device_id)
            else:
                await self._cancel_locked(device_id, "manual_control")

    async def _unconfirmed_manual_control(self, device_id: str) -> None:
        run = self._device_runs.get(device_id)
        if run is not None:
            await self._release_locked(run, "manual_control_unconfirmed")

    async def cancel_device(self, device_id: str) -> None:
        async with self.manual_control(device_id):
            pass

    async def recover(self, *, retry_interrupted: bool = True) -> datetime | None:
        """Process due runs and return the earliest outstanding boost deadline."""
        return await self._recover(retry_interrupted=retry_interrupted)

    async def _recover(
        self, run_ids: set[str] | None = None, *, retry_interrupted: bool = True,
    ) -> datetime | None:
        next_deadline: datetime | None = None
        active = await self.store.active_runs()
        for candidate in sorted(active, key=lambda run: (
            run.status != "boosting", run.deadline or run.started_at,
        )):
            if run_ids is not None and candidate.id not in run_ids:
                continue
            if candidate.rule_id in self._rule_stops or candidate.id in self._tasks:
                continue
            if not retry_interrupted and candidate.status != "boosting":
                continue
            device_id = candidate.device_id
            if device_id is None:
                if candidate.id not in self._tasks:
                    await self._finish(candidate, "failed", "interrupted_before_confirmation")
                continue
            async with self._device_section(device_id):
                current = await self._latest_device_run(device_id)
                task = self._tasks.get(candidate.id)
                if task is not None and not task.done() and not task.cancelling():
                    continue
                if current is None or current.id != candidate.id:
                    continue
                if not retry_interrupted and current.status != "boosting":
                    continue
                deadline = current.deadline if (
                    current.status == "boosting" and current.confirmed_at is not None
                ) else None
                if deadline is not None and deadline > self._now():
                    if not self._closing and (
                        current.id in self._started_device_runs
                        or (self._resume_timer is not None and self._resume_timer(current))
                    ):
                        self._started_device_runs.add(current.id)
                        if next_deadline is None or deadline < next_deadline:
                            next_deadline = deadline
                        continue
                interrupted = self._closing or deadline is None or deadline > self._now()
                await self._restore(current, interrupted=interrupted)
        return next_deadline

    async def aclose(self) -> None:
        self._closing = True
        if self._rule_stops:
            await asyncio.gather(*self._rule_stops.values(), return_exceptions=True)
        pending = list(self._tasks.values())
        for device_id in list(self._device_locks):
            async with self._device_section(device_id):
                run = self._device_runs.get(device_id)
                if run is not None:
                    self._cancel_task(run.id)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        run_ids = self._started_device_runs.copy() if self._device_guard is not None else None
        await self._recover(run_ids)
