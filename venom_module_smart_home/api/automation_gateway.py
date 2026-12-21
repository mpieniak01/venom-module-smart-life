"""Normalize device state and map typed automation actions to permitted transports."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Annotated

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..automation_models import (
    PURIFIER_LEVEL_MAX,
    PURIFIER_LEVEL_MIN,
    Mode,
    Observation,
    PurifierState,
)
from ..xiaomi_lan import LanUnavailable, XiaomiLanConfig, read_xiaomi
from . import vision_signals

if TYPE_CHECKING:
    from . import smart_home as home

SensorId = Annotated[str, Field(pattern=r"^sensor\.[a-z0-9_]+$")]
NumberId = Annotated[str, Field(pattern=r"^number\.[a-z0-9_]+$")]
_MODES: dict[str, Mode] = {"auto": "auto", "manual": "manual", "sleep": "sleep"}


class PurifierAutomationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rpm: SensorId | None = None
    favorite_level: NumberId | None = None
    lan: XiaomiLanConfig | None = None
    allow_supervised: bool = False
    allow_venom_timer: bool = False


def device_capabilities(device: home.DeviceConfig) -> list[str]:
    domain = device.entity_id.partition(".")[0]
    capabilities = ["power"] if domain in {"light", "switch", "media_player"} else []
    if device.purifier is None:
        return capabilities
    capabilities.append("purifier.mode")
    if "pm25" in device.purifier.sensors:
        capabilities.append("purifier.pm25")
    options = device.purifier.automation
    if options and (options.lan or options.rpm):
        capabilities.append("purifier.rpm")
    return capabilities


def can_supervise(device: home.DeviceConfig) -> bool:
    options = device.purifier.automation if device.purifier else None
    return bool(device.power_control and options and options.lan and options.favorite_level)


def supervision_allowed(device: home.DeviceConfig) -> bool:
    options = device.purifier.automation if device.purifier else None
    return can_supervise(device) and bool(options and options.allow_supervised)


def venom_timer_allowed(device: home.DeviceConfig) -> bool:
    options = device.purifier.automation if device.purifier else None
    return can_supervise(device) and bool(options and options.allow_venom_timer)


def _timestamp(value: str | None) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value) if value else None
    except ValueError:
        return None
    return parsed if parsed is not None and parsed.utcoffset() is not None else None


def _integer(value: str) -> int:
    number = float(value)
    if not number.is_integer():
        raise ValueError("unavailable_integer")
    return int(number)


class DeviceGateway:
    def __init__(self, config: home.SmartHomeConfig) -> None:
        from . import smart_home as home

        self.home = home
        self.devices = {home.scene_device_id(device): device for device in config.devices}

    def purifier_config(self, device_id: str) -> tuple[home.DeviceConfig, home.PurifierConfig]:
        device = self.devices.get(device_id)
        if device is None or device.purifier is None:
            raise HTTPException(422, detail="unsupported_purifier")
        return device, device.purifier

    def supports(self, device_id: str, capability: str) -> bool:
        device = self.devices.get(device_id)
        if device is None:
            return capability in vision_signals.signals(device_id)
        return capability in device_capabilities(device)

    async def sample(self, device_id: str, capability: str) -> Observation:
        device = self.devices.get(device_id)
        if device is None and device_id.startswith("vision."):
            return vision_signals.sample(device_id, capability)
        source = "home_assistant"
        try:
            if device is not None and capability in device_capabilities(device):
                purifier = device.purifier
                options = purifier.automation if purifier else None
                if capability == "purifier.rpm" and options and options.lan:
                    source = "xiaomi_lan"
                    state = await read_xiaomi(options.lan, self.home.CONFIG_DIR)
                    return Observation(
                        device_id=device_id,
                        capability=capability,
                        value=state.rpm,
                        observed_at=datetime.now(timezone.utc),
                        source=source,
                        power=state.power,
                        mode=state.mode,
                        favorite_level=state.level,
                    )
                return await self._ha_sample(device_id, device, capability)
        except (HTTPException, LanUnavailable, ValueError):
            pass
        return Observation(
            device_id=device_id,
            capability=capability,
            value=None,
            observed_at=datetime.now(timezone.utc),
            source=source,
            available=False,
        )

    async def _ha_sample(
        self, device_id: str, device: home.DeviceConfig, capability: str,
    ) -> Observation:
        async with self.home.home_assistant_client(self.home.load_token()) as client:
            if capability == "purifier.rpm":
                return await self._ha_rpm(client, device_id)
            purifier = device.purifier
            entity = device.entity_id
            if purifier and capability == "purifier.mode":
                entity = purifier.mode
            if purifier and capability == "purifier.pm25":
                entity = purifier.sensors["pm25"]
            observed_at = datetime.now(timezone.utc)
            if capability == "power":
                state = self.home.observed_power_state(await self.home.read_device(client, device))
                return Observation(
                    device_id=device_id,
                    capability=capability,
                    value=state if state in {"on", "off"} else None,
                    observed_at=observed_at,
                    source="home_assistant",
                    available=state in {"on", "off"},
                )
            snapshot = await self.home.read_snapshot(client, entity)
            value: str | float | None = None
            if capability == "purifier.mode":
                value = _MODES.get(snapshot.state.casefold())
            elif capability == "purifier.pm25":
                value = float(snapshot.state)
                observed_at = _timestamp(snapshot.last_reported or snapshot.last_updated)
                if observed_at is None:
                    raise ValueError("unavailable_pm25")
            return Observation(
                device_id=device_id,
                capability=capability,
                value=value,
                observed_at=observed_at,
                source="home_assistant",
                available=value is not None,
            )

    async def _ha_rpm(self, client: httpx.AsyncClient, device_id: str) -> Observation:
        device, purifier = self.purifier_config(device_id)
        options = purifier.automation
        if not options or not options.rpm:
            raise HTTPException(422, detail="unsupported_rpm")
        rpm, power, mode = await asyncio.gather(
            self.home.read_snapshot(client, options.rpm),
            self.home.read_snapshot(client, device.entity_id),
            self.home.read_snapshot(client, purifier.mode),
        )
        observed_at = _timestamp(rpm.last_reported or rpm.last_updated)
        actual_mode = _MODES.get(mode.state.casefold())
        if observed_at is None or power.state not in {"on", "off"} or actual_mode is None:
            raise ValueError("unavailable_rpm")
        return Observation(
            device_id=device_id,
            capability="purifier.rpm",
            value=_integer(rpm.state),
            observed_at=observed_at,
            source="home_assistant",
            power=power.state == "on",
            mode=actual_mode,
        )

    async def run_scene(self, scene_id: str) -> bool | None:
        self.home.require_device_control()
        result = await self.home.run_scene(scene_id)
        confirmed = result.get("confirmed")
        return confirmed if isinstance(confirmed, bool) else None

    async def read_purifier(self, device_id: str) -> PurifierState:
        _, purifier = self.purifier_config(device_id)
        if not purifier.automation or not purifier.automation.lan:
            raise LanUnavailable("direct_state_required")
        return await read_xiaomi(purifier.automation.lan, self.home.CONFIG_DIR)

    async def set_purifier_level(self, device_id: str, level: int) -> None:
        self.home.require_device_control()
        device, purifier = self.purifier_config(device_id)
        if not can_supervise(device) or not PURIFIER_LEVEL_MIN <= level <= PURIFIER_LEVEL_MAX:
            raise HTTPException(422, detail="unsupported_purifier")
        assert purifier.automation and purifier.automation.favorite_level
        async with self.home.home_assistant_client(self.home.load_token()) as client:
            await self.home.write_purifier_level(client, purifier.automation.favorite_level, level)

    async def set_purifier_mode(self, device_id: str, mode: Mode) -> None:
        self.home.require_device_control()
        device, purifier = self.purifier_config(device_id)
        if not can_supervise(device):
            raise HTTPException(422, detail="unsupported_purifier")
        async with self.home.home_assistant_client(self.home.load_token()) as client:
            snapshot = await self.home.read_snapshot(client, purifier.mode)
            allowed = self.home.select_state(snapshot.state, snapshot.attributes).options
            option = next((name for name in allowed if name.casefold() == mode), None)
            if option is None:
                raise HTTPException(422, detail="purifier_mode_unsupported")
            await self.home.select_purifier_mode(client, purifier, option)
