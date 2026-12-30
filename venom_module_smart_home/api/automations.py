"""Operator routes for the local automation library and diagnostics."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..automation_engine import evaluate
from ..automation_models import (
    AutomationRule,
    Decision,
    Observation,
    PurifierBoost,
    RuleId,
    RuleMemory,
    RunRecord,
    RunStatus,
    SceneAction,
)
from ..automation_store import AutomationStore, RuleConflict, RuleNotFound
from ..xiaomi_lan import LanUnavailable
from . import vision_signals
from .automation_gateway import (
    DeviceGateway,
    device_capabilities,
    supervision_allowed,
    venom_timer_allowed,
)
from .automation_runtime import database_path, rule_model, runtime, trigger_capability

router = APIRouter(prefix="/automations")


class DeviceCapability(BaseModel):
    id: str
    name: str
    capabilities: list[str]
    boost_guaranteed: bool = False
    boost_venom_timer: bool = False
    boost_supervised: bool


class SceneCapability(BaseModel):
    id: str
    name: str


class Capabilities(BaseModel):
    devices: list[DeviceCapability]
    scenes: list[SceneCapability]
    vision_labels: dict[str, dict[str, str]] = Field(default_factory=dict)


class SimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observations: list[Observation] = Field(default_factory=list, max_length=120)


class Simulation(BaseModel):
    decision: Decision
    decisions: list[Decision]
    observations: list[Observation]


class Supervision(BaseModel):
    expires_at: datetime | None


class ExecutionState(BaseModel):
    rule_id: RuleId
    status: RunStatus
    deadline: datetime | None
    restored: bool | None
    confirmation_delayed: bool


class ExecutionSnapshot(BaseModel):
    server_time: datetime
    runs: list[ExecutionState]


@contextmanager
def rule_storage(*, write: bool = False) -> Iterator[AutomationStore | None]:
    from . import smart_home as home

    try:
        store = AutomationStore(database_path())
        if write:
            home.require_device_control()
            store.initialize()
        yield store if write or store.has_schema() else None
    except RuleNotFound as exc:
        raise HTTPException(404, detail="automation_not_found") from exc
    except RuleConflict as exc:
        raise HTTPException(409, detail="automation_conflict") from exc
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise HTTPException(503, detail="automation_store_unavailable") from exc


def execution_snapshot() -> ExecutionSnapshot:
    with rule_storage() as store:
        runs = store.current_runs() if store is not None else []
    return ExecutionSnapshot(
        server_time=datetime.now(timezone.utc),
        runs=[
            ExecutionState(
                rule_id=run.rule_id, status=run.status,
                deadline=run.deadline if run.confirmed else None,
                restored=run.restored,
                confirmation_delayed=run.status == "restoring" and run.error is not None,
            )
            for run in runs
        ],
    )


async def execution_events() -> AsyncIterator[str]:
    with runtime.run_updates() as changed:
        while True:
            changed.clear()
            try:
                snapshot = await asyncio.to_thread(execution_snapshot)
            except HTTPException:
                # The browser reconnects and reads a new snapshot when storage recovers.
                return
            yield f"data: {snapshot.model_dump_json()}\n\n"
            await changed.wait()


@router.get("/events")
async def stream_executions() -> StreamingResponse:
    return StreamingResponse(
        execution_events(), media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


def stored_rule(rule_id: str) -> AutomationRule:
    with rule_storage() as store:
        row = store.get(rule_id) if store is not None else None
        if row is None:
            raise RuleNotFound(rule_id)
        return rule_model(row)


def validate_rule(rule: AutomationRule) -> None:
    from . import smart_home as home

    config = home.load_device_config()
    gateway = DeviceGateway(config)
    if not gateway.supports(rule.trigger.device_id, trigger_capability(rule)):
        raise HTTPException(422, detail="unsupported_automation_source")
    if (
        rule.trigger.device_id not in gateway.devices
        and rule.trigger.device_id.startswith("vision.")
    ):
        vision_signals.validate_trigger(rule.trigger)
    if isinstance(rule.action, SceneAction):
        if not any(row.id == rule.action.scene_id for row, _ in home.configured_scenes(config)):
            raise HTTPException(422, detail="scene_not_found")
    elif rule.enabled and not venom_timer_allowed(gateway.devices[rule.trigger.device_id]):
        raise HTTPException(409, detail="purifier_unattended_not_verified")


def rule_definition(rule: AutomationRule) -> dict:
    return rule.model_dump(mode="json", exclude={"id", "revision"})


@router.get("")
async def list_automations(response: Response) -> list[AutomationRule]:
    response.headers["Cache-Control"] = "no-store"
    with rule_storage() as store:
        return [rule_model(row) for row in store.list()] if store is not None else []


@router.get("/capabilities")
async def capabilities(response: Response) -> Capabilities:
    from . import smart_home as home

    response.headers["Cache-Control"] = "no-store"
    config = home.load_device_config()
    return Capabilities(
        vision_labels=vision_signals.labels(),
        devices=[
            DeviceCapability(
                id=home.scene_device_id(device),
                name=device.name,
                capabilities=device_capabilities(device),
                boost_supervised=supervision_allowed(device),
                boost_venom_timer=venom_timer_allowed(device),
            )
            for device in config.devices if device_capabilities(device)
        ] + [
            DeviceCapability(
                id=key, name=f"Vision · {name}", capabilities=vision_signals.signals(key),
                boost_supervised=False,
            )
            for key, name in vision_signals.sources().items()
            if key not in DeviceGateway(config).devices
        ],
        scenes=[
            SceneCapability(id=row.id, name=scene.name)
            for row, scene in home.configured_scenes(config)
        ],
    )


@router.post("", status_code=201)
async def create_automation(rule: AutomationRule) -> AutomationRule:
    if rule.enabled or rule.revision != 1:
        raise HTTPException(422, detail="automation_must_start_disabled")
    validate_rule(rule)
    with rule_storage(write=True) as store:
        assert store is not None
        return rule_model(store.create(rule.id, rule_definition(rule)))


@router.put("/{rule_id}")
async def update_automation(rule_id: RuleId, rule: AutomationRule) -> AutomationRule:
    if rule_id != rule.id:
        raise HTTPException(422, detail="automation_id_mismatch")
    # Disabling an existing rule must also work if one of its devices was removed.
    prior = stored_rule(rule_id)
    if rule.enabled or rule.trigger != prior.trigger or rule.action != prior.action:
        validate_rule(rule)
    if rule.enabled and not prior.enabled and isinstance(rule.action, PurifierBoost):
        from . import smart_home as home

        try:
            await DeviceGateway(home.load_device_config()).read_purifier(rule.action.device_id)
        except LanUnavailable as exc:
            raise HTTPException(409, detail="purifier_lan_unavailable") from exc
    with rule_storage(write=True) as store:
        assert store is not None
        updated = rule_model(store.update(rule_id, rule.revision, rule_definition(rule)))
    await runtime.stop_rule(rule_id)
    return updated


@router.delete("/{rule_id}", status_code=204)
async def delete_automation(rule_id: RuleId, revision: Annotated[int, Query(ge=1)]) -> Response:
    with rule_storage(write=True) as store:
        assert store is not None
        store.delete(rule_id, revision)
    await runtime.stop_rule(rule_id)
    return Response(status_code=204)


@router.get("/{rule_id}/runs")
async def execution_history(
    rule_id: RuleId, response: Response, limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[RunRecord]:
    response.headers["Cache-Control"] = "no-store"
    with rule_storage() as store:
        return [] if store is None else store.list_runs(limit, rule_id=rule_id)


@router.post("/{rule_id}/simulate")
async def simulate(rule_id: RuleId, request: SimulationRequest | None = None) -> Simulation:
    from . import smart_home as home

    rule = stored_rule(rule_id).model_copy(update={"enabled": True})
    now = datetime.now(timezone.utc)
    replay = bool(request and request.observations)
    if request and request.observations:
        samples = request.observations
    else:
        gateway = DeviceGateway(home.load_device_config())
        samples = [await gateway.sample(rule.trigger.device_id, trigger_capability(rule))]
        now = datetime.now(timezone.utc)
    memory = RuleMemory()
    decisions = []
    for sample in samples:
        virtual_now = min(sample.observed_at, now) if replay else now
        decision, memory = evaluate(rule, sample, memory, now=virtual_now)
        decisions.append(decision)
    last = next((row for row in reversed(decisions) if row.triggered), decisions[-1])
    return Simulation(decision=last, decisions=decisions, observations=samples)


@router.get("/{rule_id}/supervise")
async def supervision(rule_id: RuleId, response: Response) -> Supervision:
    response.headers["Cache-Control"] = "no-store"
    return Supervision(expires_at=runtime.supervision_expires(stored_rule(rule_id)))


@router.post("/{rule_id}/supervise")
async def start_supervision(rule_id: RuleId) -> Supervision:
    from . import smart_home as home

    rule = stored_rule(rule_id)
    if rule.enabled or not isinstance(rule.action, PurifierBoost):
        raise HTTPException(409, detail="automation_supervision_unsupported")
    gateway = DeviceGateway(home.load_device_config())
    target = gateway.devices.get(rule.action.device_id)
    if target is None or not supervision_allowed(target):
        raise HTTPException(409, detail="automation_supervision_unsupported")
    if rule.action.duration_seconds >= 300:
        raise HTTPException(422, detail="automation_duration_exceeds_supervision")
    try:
        await gateway.read_purifier(rule.action.device_id)
    except LanUnavailable as exc:
        raise HTTPException(409, detail="purifier_lan_unavailable") from exc
    return Supervision(expires_at=await runtime.open_supervision(rule))


@router.delete("/{rule_id}/supervise", status_code=204)
async def stop_supervision(rule_id: RuleId) -> Response:
    stored_rule(rule_id)
    if runtime.engine is None:
        raise HTTPException(503, detail="automation_runner_unavailable")
    await runtime.stop_rule(rule_id)
    return Response(status_code=204)
