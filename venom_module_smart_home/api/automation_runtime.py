"""Operate one background automation engine per local module database."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import HTTPException

from ..automation_engine import AutomationEngine
from ..automation_models import AutomationRule, PurifierBoost, RpmFall
from ..automation_store import AutomationStore, StoredRule, automation_leader
from .automation_gateway import (
    DeviceGateway,
    can_supervise,
    device_capabilities,
    supervision_allowed,
)

if TYPE_CHECKING:
    from . import smart_home as home

logger = logging.getLogger(__name__)
_SCAN_SECONDS = 2
_SUPERVISION_DURATION = timedelta(minutes=5)


def database_path() -> Path:
    from . import smart_home as home

    return home.resolve_module_state_path(module_id="smart_home", file_name="home.sqlite3")


def rule_model(row: StoredRule) -> AutomationRule:
    return AutomationRule.model_validate({**row.definition, "id": row.id, "revision": row.revision})


def trigger_capability(rule: AutomationRule) -> str:
    trigger = rule.trigger
    return "purifier.rpm" if isinstance(trigger, RpmFall) else trigger.capability


@asynccontextmanager
async def command_guard(path: Path) -> AsyncIterator[None]:
    deadline = asyncio.get_running_loop().time() + 20
    while True:
        with automation_leader(path, suffix=".commands.sqlite3") as acquired:
            if acquired:
                yield
                return
        if asyncio.get_running_loop().time() >= deadline:
            raise HTTPException(503, detail="automation_control_busy")
        await asyncio.sleep(0.05)


class AutomationRuntime:
    def __init__(self) -> None:
        self.engine: AutomationEngine | None = None
        self._leases: dict[str, tuple[int, datetime]] = {}
        self._supervision_lock = asyncio.Lock()

    def supervision_expires(self, rule: AutomationRule) -> datetime | None:
        lease = self._leases.get(rule.id)
        now = datetime.now(timezone.utc)
        return lease[1] if lease and lease[0] == rule.revision and lease[1] > now else None

    async def open_supervision(self, rule: AutomationRule) -> datetime:
        async with self._supervision_lock:
            engine = self.engine
            if engine is None:
                raise HTTPException(503, detail="automation_runner_unavailable")
            if self.supervision_expires(rule) is not None:
                raise HTTPException(409, detail="automation_supervision_active")
            await engine.stop_rule(rule.id)
            if engine is not self.engine:
                raise HTTPException(503, detail="automation_runner_unavailable")
            expires = datetime.now(timezone.utc) + _SUPERVISION_DURATION
            self._leases[rule.id] = (rule.revision, expires)
            return expires

    async def stop_rule(self, rule_id: str) -> None:
        async with self._supervision_lock:
            self._leases.pop(rule_id, None)
            if self.engine is not None:
                await self.engine.stop_rule(rule_id)

    async def _allowed(self, store: AutomationStore, rule: AutomationRule) -> bool:
        from . import smart_home as home

        try:
            home.require_device_control()
            row = store.get(rule.id)
            if row is None:
                return False
            current = rule_model(row)
            gateway = DeviceGateway(home.load_device_config())
        except (HTTPException, OSError, sqlite3.Error, ValueError):
            return False
        source = gateway.devices.get(rule.trigger.device_id)
        if (
            current.revision != rule.revision
            or source is None
            or trigger_capability(rule) not in device_capabilities(source)
        ):
            return False
        if not isinstance(rule.action, PurifierBoost):
            return current.enabled
        target = gateway.devices.get(rule.action.device_id)
        until = self.supervision_expires(current)
        return (
            target is not None
            and supervision_allowed(target)
            and until is not None
            and until - datetime.now(timezone.utc) > timedelta(seconds=rule.action.duration_seconds)
        )

    def _active(self, rule: AutomationRule, gateway: DeviceGateway) -> bool:
        if not isinstance(rule.action, PurifierBoost):
            return rule.enabled
        target = gateway.devices.get(rule.action.device_id)
        return (
            target is not None and supervision_allowed(target)
            and self.supervision_expires(rule) is not None
        )

    async def _poll(self, store: AutomationStore, gateway: DeviceGateway) -> None:
        from . import smart_home as home

        async def allowed(rule: AutomationRule) -> bool:
            return await self._allowed(store, rule)

        engine = AutomationEngine(
            store, gateway, allow_start=allowed, device_guard=lambda _: command_guard(store.path),
        )
        self.engine = engine
        previous: dict[str, int] = {}
        recovery_due = 0.0
        try:
            while True:
                try:
                    config = home.load_device_config()
                    gateway.devices = DeviceGateway(config).devices
                    if asyncio.get_running_loop().time() >= recovery_due:
                        await engine.recover()
                        recovery_due = asyncio.get_running_loop().time() + 10
                    rules = [rule_model(row) for row in store.list()]
                    active = {rule.id: rule for rule in rules if self._active(rule, gateway)}
                    for key, revision in previous.items():
                        if key not in active or active[key].revision != revision:
                            if self._leases.get(key, (0, None))[0] == revision:
                                self._leases.pop(key, None)
                            await engine.stop_rule(key)
                    previous = {key: rule.revision for key, rule in active.items()}
                    sources = {
                        (rule.trigger.device_id, trigger_capability(rule))
                        for rule in active.values()
                    }
                    samples = await asyncio.gather(*(gateway.sample(*source) for source in sources))
                    by_source = {
                        (sample.device_id, sample.capability): sample for sample in samples
                    }
                    for rule in active.values():
                        source = (rule.trigger.device_id, trigger_capability(rule))
                        effective = rule.model_copy(update={"enabled": True})
                        await engine.observe(effective, by_source[source])
                except (HTTPException, OSError, sqlite3.Error, ValueError):
                    engine.reset_observations()
                await asyncio.sleep(_SCAN_SECONDS)
        finally:
            self._leases.clear()
            try:
                await engine.aclose()
            finally:
                self.engine = None

    async def run(self) -> None:
        from . import smart_home as home

        while True:
            try:
                home.require_device_control()
                config = home.load_device_config()
                path = database_path()
                with automation_leader(path) as leader:
                    if leader:
                        store = AutomationStore(path)
                        store.initialize()
                        await self._poll(store, DeviceGateway(config))
            except HTTPException:
                pass
            except (OSError, sqlite3.Error, ValueError) as exc:
                logger.warning("Smart Home automation runtime unavailable: %s", type(exc).__name__)
            await asyncio.sleep(_SCAN_SECONDS)


runtime = AutomationRuntime()


@asynccontextmanager
async def manual_device_control(
    device: home.DeviceConfig,
) -> AsyncIterator[Callable[[bool | None], None]]:
    from . import smart_home as home

    if not can_supervise(device):
        yield lambda confirmed: None
        return
    engine = runtime.engine
    if engine is None:
        path = database_path()
        store = AutomationStore(path)
        if store.has_schema():
            engine = AutomationEngine(
                store, DeviceGateway(home.load_device_config()),
                device_guard=lambda _: command_guard(path),
            )
    if engine is None:
        yield lambda confirmed: None
        return
    async with engine.manual_control(home.scene_device_id(device)) as confirm_manual:
        yield confirm_manual
