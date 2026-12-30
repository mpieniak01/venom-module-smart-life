from __future__ import annotations

import asyncio
import base64
import json
import math
import os
import re
import sqlite3
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import aclosing, asynccontextmanager, contextmanager, nullcontext, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketException,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.background import BackgroundTask
from starlette.requests import HTTPConnection
from venom_core.api import transport_access
from venom_core.api.transport_access import is_localhost_request, require_operator_request
from venom_core.core.module_data_policy import (
    ensure_module_mutation_allowed,
    resolve_module_state_path,
)

from ..activity_scheduler import monitor_phone
from ..automation_models import PURIFIER_LEVEL_MAX, PURIFIER_LEVEL_MIN, Level
from ..home_store import SceneConflict, SceneNotFound, SceneStore, StoredScene
from ..vacuum_map import MapSummary, map_sensors, summarize
from .activity import router as activity_router
from .automation_gateway import NumberId, PurifierAutomationConfig
from .automation_runtime import manual_device_control
from .automation_runtime import runtime as automation_runtime
from .automations import router as automations_router
from .camera_analysis import (
    CameraAnalysisConfig,
    CameraAnalysisView,
    CameraMonitor,
    capture_process,
)
from .camera_control import (
    CameraCommand,
    CameraControlConfig,
    CameraControlResult,
    CameraControlState,
    plan_camera_command,
    read_camera_controls,
)
from .camera_follow import FollowSample, FollowStop
from .camera_live import PREVIEW_FRESH_SECONDS, CameraLive, CameraMovement
from .ha_socket import HomeAssistantSocketError, daily_energy, state_changes
from .ha_startup import (
    NativeHomeAssistantConfig,
    run_native_home_assistant,
    start_home_assistant,
)
from .operator_access import is_same_origin_request
from .smart_tv import monitor as monitor_smart_tv
from .smart_tv import router as smart_tv_router
from .weather import router as weather_router

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
CONFIG_DIR = Path.home() / ".config" / "venom"
EntityId = Annotated[str, Field(pattern=r"^(light|switch|vacuum|camera|media_player)\.[a-z0-9_]+$")]
InfoEntityId = Annotated[
    str, Field(pattern=r"^(sensor|binary_sensor|select|switch|event|light)\.[a-z0-9_]+$")
]
LightId = Annotated[str, Field(pattern=r"^light\.[a-z0-9_]+$")]
SelectId = Annotated[str, Field(pattern=r"^select\.[a-z0-9_]+$")]
MediaPlayerId = Annotated[str, Field(pattern=r"^media_player\.[a-z0-9_]+$")]
RemoteId = Annotated[str, Field(pattern=r"^remote\.[a-z0-9_]+$")]
ScriptId = Annotated[str, Field(pattern=r"^script\.[a-z0-9_]+$")]
AppName = Annotated[str, Field(min_length=1, max_length=100)]
SceneId = Annotated[str, Field(pattern=r"^scene\.[a-z0-9_]+$")]
SceneKey = Annotated[str, Field(pattern=r"^[a-z0-9_]{1,60}$")]
DeviceKey = Annotated[str, Field(pattern=r"^[a-z0-9_][a-z0-9_.-]{0,119}$")]
DeviceType = Literal["camera", "outlet"]
SensorId = Annotated[str, Field(pattern=r"^sensor\.[a-z0-9_]+$")]
Channel = Annotated[int, Field(strict=True, ge=0, le=255)]
Metric = Literal["pm25", "filter_life", "filter_used", "filter_left"]
Rgb = tuple[Channel, Channel, Channel]
RemoteKey = Literal["up", "down", "left", "right", "ok", "back", "home"]
REMOTE_KEYS: dict[RemoteKey, str] = {
    "up": "CursorUp",
    "down": "CursorDown",
    "left": "CursorLeft",
    "right": "CursorRight",
    "ok": "Confirm",
    "back": "Back",
    "home": "Home",
}
VacuumAction = Literal["start", "pause", "stop", "return_to_base"]
# Home Assistant VacuumEntityFeature, allowed starting states and observed results.
VACUUM_ACTIONS: dict[VacuumAction, tuple[int, set[str], set[str]]] = {
    "start": (8192, {"docked", "idle", "paused"}, {"cleaning"}),
    "pause": (4, {"cleaning"}, {"paused"}),
    "stop": (8, {"cleaning", "paused", "returning"}, {"idle", "docked"}),
    "return_to_base": (16, {"cleaning", "paused", "idle"}, {"returning", "docked"}),
}


class PurifierConfig(BaseModel):
    mode: SelectId
    sensors: dict[Metric, SensorId] = Field(default_factory=dict)
    automation: PurifierAutomationConfig | None = None


class DetailEntityConfig(BaseModel):
    entity_id: InfoEntityId
    name: Annotated[str, Field(min_length=1, max_length=100)]
    unit: Annotated[str, Field(max_length=32)] | None = None
    history: bool = False
    chart: bool = False


class TelevisionConfig(BaseModel):
    ambilight: LightId | None = None
    remote: RemoteId | None = None
    apps: SelectId | None = None
    app_allowlist: list[AppName] | None = Field(default=None, max_length=100)
    music_script: ScriptId | None = None
    youtube_player: MediaPlayerId | None = None


class DeviceConfig(BaseModel):
    entity_id: EntityId
    device_id: DeviceKey | None = None
    name: str
    conversation_aliases: list[AppName] = Field(default_factory=list, max_length=24)
    power_control: bool = False
    vacuum_control: bool = False
    vacuum_mode: SelectId | None = None
    energy_sensor: SensorId | None = None
    purifier: PurifierConfig | None = None
    television: TelevisionConfig | None = None
    device_type: DeviceType | None = None
    camera_analysis: CameraAnalysisConfig | None = None
    camera_control: CameraControlConfig | None = None
    brightness_members: list[LightId] = Field(default_factory=list)
    details: list[DetailEntityConfig] = Field(default_factory=list, max_length=24)


    @model_validator(mode="after")
    def check_television(self) -> DeviceConfig:
        if (self.television is not None) != self.entity_id.startswith("media_player."):
            raise ValueError("Media players require explicit television control")
        if self.camera_analysis is not None and self.device_type != "camera":
            raise ValueError("Camera analysis can only be configured for a camera")
        if self.camera_control is not None and (
            self.device_type != "camera" or not self.entity_id.startswith("switch.")
        ):
            raise ValueError("Camera controls require a configured camera power switch")
        return self


class SceneLight(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: Literal["on", "off"]
    brightness: Annotated[int, Field(ge=1, le=255)] | None = None
    color_temp_kelvin: Annotated[int, Field(gt=0)] | None = None


class SceneConfig(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    description: Annotated[str, Field(min_length=1, max_length=240)] | None = None
    entity_id: SceneId | None = None
    lights: dict[DeviceKey, SceneLight] = Field(default_factory=dict, max_length=16)

    @model_validator(mode="after")
    def check_target(self) -> SceneConfig:
        if bool(self.entity_id) == bool(self.lights):
            raise ValueError("A scene requires one Home Assistant entity or a set of lights")
        return self


class SmartHomeConfig(BaseModel):
    devices: list[DeviceConfig] = Field(min_length=1)
    native_home_assistant: NativeHomeAssistantConfig | None = None
    scenes: dict[SceneKey, SceneConfig] = Field(default_factory=dict, max_length=20)

    @model_validator(mode="after")
    def check_device_ids(self) -> SmartHomeConfig:
        ids = [device.device_id or device.entity_id for device in self.devices]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate Smart Home device ID")
        entities = {device.entity_id for device in self.devices}
        if len(entities) != len(self.devices):
            raise ValueError("Duplicate Smart Home entity ID")
        return self


class SceneEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: Annotated[str, Field(min_length=1, max_length=100)]
    description: Annotated[str, Field(min_length=1, max_length=240)] | None = None
    lights: dict[DeviceKey, SceneLight] = Field(min_length=1, max_length=16)


class SceneCreate(SceneEdit):
    id: SceneKey


class SceneUpdate(SceneEdit):
    revision: Annotated[int, Field(ge=1)]


class SceneCapability(BaseModel):
    entity_id: DeviceKey
    name: str
    brightness: bool
    color_temperature: bool


class SceneLightView(BaseModel):
    entity_id: DeviceKey
    name: str
    state: Literal["on", "off"]
    brightness: int | None = None
    brightness_pct: int | None = None
    color_temp_kelvin: int | None = None


class SceneView(BaseModel):
    id: str
    name: str
    available: bool
    revision: int
    editable: bool
    description: str | None = None
    lights: list[SceneLightView] = Field(default_factory=list)


class LightState(BaseModel):
    brightness_supported: bool
    rgb_supported: bool
    effect: str | None = None
    effects: list[str] = Field(default_factory=list)
    min_kelvin: int | None = None
    max_kelvin: int | None = None
    brightness: Channel | None = None
    brightness_pct: int | None = None
    member_brightness: dict[str, Channel | None] = Field(default_factory=dict)
    rgb: tuple[int, int, int] | None = None
    kelvin: int | None = None


class Measurement(BaseModel):
    state: str
    unit: str | None = None


class SelectState(BaseModel):
    mode: str | None = None
    options: list[str]


class PurifierSpeed(BaseModel):
    level: Level | None
    min: int = PURIFIER_LEVEL_MIN
    max: int = PURIFIER_LEVEL_MAX
    rpm: int | None = None


class PurifierState(SelectState):
    measurements: dict[Metric, Measurement]
    speed: PurifierSpeed | None = None


class TelevisionPower(BaseModel):
    state: Literal["on", "off"] | None
    can_turn_on: bool
    can_turn_off: bool


class TelevisionState(BaseModel):
    power: TelevisionPower
    ambilight: LightId | None = None
    remote: bool | None = None
    volume_step: bool
    muted: bool | None = None
    apps: list[str] = Field(default_factory=list)
    music: bool = False
    youtube_link: bool = False


class DeviceState(BaseModel):
    entity_id: EntityId
    name: str
    power_control: bool = False
    state: str
    device_type: DeviceType | None = None
    camera_controls: bool = False
    camera_live: bool = False
    vacuum_actions: list[VacuumAction] = Field(default_factory=list)
    vacuum_mode: SelectState | None = None
    energy_history: bool = False
    light: LightState | None = None
    purifier: PurifierState | None = None
    television: TelevisionState | None = None


class InfoReading(Measurement):
    entity_id: InfoEntityId
    name: str


class DeviceInfo(BaseModel):
    vacuum_map: MapSummary | None = None
    state: str
    last_changed: str | None = None
    last_updated: str | None = None
    color_mode: str | None = None
    effect: str | None = None
    readings: list[InfoReading]


@dataclass(frozen=True, slots=True)
class EntitySnapshot:
    state: str
    attributes: dict
    last_changed: str | None = None
    last_updated: str | None = None
    last_reported: str | None = None


class VacuumRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: VacuumAction


class PowerRequest(BaseModel):
    state: Literal["on", "off"]


class LightSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BrightnessRequest(LightSetting):
    kind: Literal["brightness"]
    value: Annotated[int, Field(strict=True, ge=1, le=100)]


class RawBrightnessRequest(LightSetting):
    kind: Literal["brightness_raw"]
    value: Annotated[int, Field(strict=True, ge=1, le=255)]


class ColorRequest(LightSetting):
    kind: Literal["rgb"]
    value: Rgb


class TemperatureRequest(LightSetting):
    kind: Literal["temperature"]
    value: Annotated[int, Field(strict=True, gt=0)]


class EffectRequest(LightSetting):
    kind: Literal["effect"]
    value: Annotated[str, Field(min_length=1, max_length=100)]


LightRequest = (
    BrightnessRequest | RawBrightnessRequest | ColorRequest | TemperatureRequest | EffectRequest
)


class ModeRequest(BaseModel):
    mode: Annotated[str, Field(min_length=1, max_length=100)]


class PurifierLevelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: Level = Field(strict=True)


class TelevisionCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VolumeCommand(TelevisionCommand):
    action: Literal["volume_up", "volume_down"]


class MuteCommand(TelevisionCommand):
    action: Literal["mute"]
    muted: bool


class AppCommand(TelevisionCommand):
    action: Literal["app"]
    option: AppName


class RemoteCommand(TelevisionCommand):
    action: Literal["remote"]
    key: RemoteKey


class MusicCommand(TelevisionCommand):
    action: Literal["music"]


class YouTubeLinkCommand(TelevisionCommand):
    action: Literal["youtube_link"]
    url: Annotated[str, Field(min_length=1, max_length=2048)]


TVRequest = (
    VolumeCommand | MuteCommand | AppCommand | MusicCommand | RemoteCommand | YouTubeLinkCommand
)


class PowerResult(BaseModel):
    device: DeviceState
    confirmed: bool
    accepted: bool = False


class HistoryPoint(BaseModel):
    at: datetime
    state: str


class HistorySeries(BaseModel):
    kind: Literal["state", "mode", "reading", "event", "daily_energy"] | Metric
    points: list[HistoryPoint]
    label: str | None = None
    unit: str | None = None
    chart: bool | None = None


def smart_home_request(request: HTTPConnection) -> None:
    if request.scope["type"] == "websocket":
        allows = getattr(transport_access, "allows_operator_conversation", None)
        if allows is None or not allows(request):
            raise WebSocketException(code=1008)
        return
    if is_localhost_request(request) and request.url.hostname not in LOCAL_HOSTS:
        raise HTTPException(403, detail="local_access_required")
    require_operator_request(request)
    if request.scope.get("method") in {"POST", "PUT", "PATCH", "DELETE"}:
        if not is_same_origin_request(request):
            raise HTTPException(403, detail="same_origin_required")
        require_device_control()


def require_device_control() -> None:
    try:
        ensure_module_mutation_allowed(module_id="smart_home", operation_name="device_control")
    except PermissionError as exc:
        raise HTTPException(403, detail="mutation_disabled") from exc


async def start_configured_home_assistant() -> None:
    try:
        ensure_module_mutation_allowed(
            module_id="smart_home", operation_name="start_home_assistant"
        )
        config, token = load_config()
    except (PermissionError, HTTPException):
        return
    async with home_assistant_client(token) as client:
        if config.native_home_assistant is None:
            await start_home_assistant(client)
        else:
            await run_native_home_assistant(client, config.native_home_assistant)


@asynccontextmanager
async def smart_home_lifespan(app: FastAPI) -> AsyncIterator[None]:
    flag = os.getenv("NEXT_PUBLIC_FEATURE_SMART_HOME", "").strip().lower()
    if flag not in {"1", "true", "yes", "on"}:
        yield
        return

    app.state.smart_life_camera_monitors = {}
    startup = asyncio.create_task(start_configured_home_assistant())
    automation_task = asyncio.create_task(automation_runtime.run(), name="smart-home-automations")
    tv_task = asyncio.create_task(monitor_smart_tv(), name="smart-tv-catalog")
    phone_task = asyncio.create_task(monitor_phone(), name="smart-life-phone")
    try:
        try:
            config, token = load_config()
        except HTTPException:
            yield
            return
        monitors = {
            device.entity_id: CameraMonitor(device.camera_analysis, device.entity_id)
            for device in config.devices if device.camera_analysis is not None
        }
        if not monitors:
            yield
            return
        app.state.smart_life_camera_monitors = monitors
        async with home_assistant_client(token) as client:
            tasks = [
                asyncio.create_task(monitor.listen(client, token)) for monitor in monitors.values()
            ]
            try:
                yield
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await asyncio.gather(
                    *(monitor.live.close() for monitor in monitors.values() if monitor.live),
                )
    finally:
        automation_task.cancel()
        tv_task.cancel()
        startup.cancel()
        phone_task.cancel()
        await asyncio.gather(phone_task, return_exceptions=True)
        with suppress(asyncio.CancelledError):
            await tv_task
        with suppress(asyncio.CancelledError):
            await startup
        with suppress(asyncio.CancelledError):
            await automation_task


router = APIRouter(
    prefix="/api/v1/smart-home",
    tags=["smart-home"],
    lifespan=smart_home_lifespan,
    dependencies=[Depends(smart_home_request)],
)
router.include_router(activity_router)
router.include_router(weather_router)
router.include_router(smart_tv_router)
router.include_router(automations_router)


def load_device_config() -> SmartHomeConfig:
    try:
        return SmartHomeConfig.model_validate_json(
            (CONFIG_DIR / "smart-home.json").read_text(encoding="utf-8")
        )
    except (OSError, ValidationError, UnicodeError) as exc:
        raise HTTPException(503, detail="not_configured") from exc


def load_config() -> tuple[SmartHomeConfig, str]:
    return load_device_config(), load_token()


def load_token() -> str:
    try:
        token = (CONFIG_DIR / "smart-home.token").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as exc:
        raise HTTPException(503, detail="not_configured") from exc
    if not token:
        raise HTTPException(503, detail="not_configured")
    return token


def configured_device(config: SmartHomeConfig, entity_id: str) -> DeviceConfig:
    device = next((item for item in config.devices if item.entity_id == entity_id), None)
    if device is None:
        raise HTTPException(404, detail="device_not_found")
    return device


def home_assistant_client(token: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url="http://127.0.0.1:8123/api/",
        headers={"Authorization": f"Bearer {token}"},
        timeout=4.0,
        trust_env=False,
    )


async def query(
    client: httpx.AsyncClient, method: str, path: str, **kwargs
) -> httpx.Response:
    try:
        result = await client.request(method, path, **kwargs)
    except httpx.RequestError as exc:
        raise HTTPException(502, detail="home_assistant_unreachable") from exc
    if result.status_code in {401, 403}:
        raise HTTPException(502, detail="home_assistant_auth")
    if not result.is_success and not (result.status_code == 404 and path.startswith("states/")):
        raise HTTPException(502, detail="home_assistant_error")
    return result


def optional_text(value: object) -> str | None:
    return value if isinstance(value, str) else None


async def read_snapshot(client: httpx.AsyncClient, entity_id: str) -> EntitySnapshot:
    result = await query(client, "GET", f"states/{entity_id}")
    if not result.is_success:
        return EntitySnapshot("unavailable", {})
    try:
        payload = result.json()
        state = payload["state"]
        attributes = payload.get("attributes", {})
        if isinstance(state, str) and isinstance(attributes, dict):
            return EntitySnapshot(
                state,
                attributes,
                last_changed=optional_text(payload.get("last_changed")),
                last_updated=optional_text(payload.get("last_updated")),
                last_reported=optional_text(payload.get("last_reported")),
            )
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(502, detail="home_assistant_error") from exc
    raise HTTPException(502, detail="home_assistant_error")


async def read_entity(client: httpx.AsyncClient, entity_id: str) -> tuple[str, dict]:
    snapshot = await read_snapshot(client, entity_id)
    return snapshot.state, snapshot.attributes


def light_state(attributes: dict) -> LightState:
    supported = set(attributes.get("supported_color_modes") or [])
    raw = attributes.get("brightness")
    brightness = raw if type(raw) is int and 0 <= raw <= 255 else None
    temperature = "color_temp" in supported
    return LightState(
        brightness_supported=bool(supported - {"onoff", "unknown"}),
        rgb_supported=bool(supported & {"rgb", "rgbw", "rgbww", "hs", "xy"}),
        effect=optional_text(attributes.get("effect")),
        effects=attributes.get("effect_list") or [],
        min_kelvin=attributes.get("min_color_temp_kelvin") if temperature else None,
        max_kelvin=attributes.get("max_color_temp_kelvin") if temperature else None,
        brightness=brightness,
        brightness_pct=brightness_percent(brightness) if brightness is not None else None,
        rgb=attributes.get("rgb_color"),
        kelvin=attributes.get("color_temp_kelvin"),
    )


def brightness_percent(value: int) -> int:
    if value in {0, 255}:
        return 100 if value == 255 else 0
    return max(1, min(99, round(value * 100 / 255)))


def brightness_matches(light: LightState | None, target: int) -> bool:
    if light is None:
        return False
    levels = light.member_brightness.values() if light.member_brightness else (light.brightness,)
    # Xiaomi quantizes intermediate levels to the device's brightness steps.
    tolerance = 0 if target == 255 else 2
    return all(level is not None and abs(level - target) <= tolerance for level in levels)


def select_state(state: str, attributes: dict) -> SelectState:
    return SelectState(
        mode=state if state not in {"unavailable", "unknown"} else None,
        options=attributes.get("options") or [],
    )


def read_integer_state(state: str) -> int | None:
    try:
        value = float(state)
    except ValueError:
        return None
    return int(value) if value.is_integer() else None


async def read_purifier_speed(
    client: httpx.AsyncClient, config: PurifierAutomationConfig | None,
) -> PurifierSpeed | None:
    if config is None or config.favorite_level is None:
        return None
    readings = await asyncio.gather(
        *(read_entity(client, entity) for entity in (config.favorite_level, config.rpm) if entity),
    )
    level = read_integer_state(readings[0][0])
    rpm = read_integer_state(readings[1][0]) if config.rpm else None
    if level is not None and not PURIFIER_LEVEL_MIN <= level <= PURIFIER_LEVEL_MAX:
        level = None
    return PurifierSpeed(level=level, rpm=rpm if rpm is not None and rpm >= 0 else None)


async def read_purifier(client: httpx.AsyncClient, purifier: PurifierConfig) -> PurifierState:
    mode_result, speed, *values = await asyncio.gather(
        read_entity(client, purifier.mode),
        read_purifier_speed(client, purifier.automation),
        *(read_entity(client, entity_id) for entity_id in purifier.sensors.values()),
    )
    mode, attributes = mode_result
    return PurifierState(
        **select_state(mode, attributes).model_dump(),
        speed=speed,
        measurements={
            metric: Measurement(state=state, unit=attrs.get("unit_of_measurement"))
            for metric, (state, attrs) in zip(purifier.sensors, values, strict=True)
        },
    )


async def read_television(
    client: httpx.AsyncClient, television: TelevisionConfig, state: str, attributes: dict,
) -> TelevisionState:
    # Home Assistant MediaPlayerEntityFeature: TURN_ON, TURN_OFF, VOLUME_STEP and VOLUME_MUTE.
    supported = attributes.get("supported_features")
    features = supported if type(supported) is int else 0
    active = state in {"on", "playing", "paused", "idle", "buffering"}
    power_state = "on" if active else "off" if state in {"off", "standby"} else None
    muted = attributes.get("is_volume_muted")
    apps = []
    if television.apps:
        app_state, app_attributes = await read_entity(client, television.apps)
        options = app_attributes.get("options")
        # A launcher may have options without a currently selected application.
        if app_state != "unavailable" and isinstance(options, list):
            apps = [
                option for option in options if isinstance(option, str) and 1 <= len(option) <= 100
            ]
    if television.app_allowlist is not None:
        apps = [name for name in dict.fromkeys(television.app_allowlist) if name in apps]
    remote = None
    if television.remote:
        remote_state, _ = await read_entity(client, television.remote)
        remote = remote_state in {"on", "off"}
    return TelevisionState(
        power=TelevisionPower(
            state=power_state, can_turn_on=bool(features & 128), can_turn_off=bool(features & 256),
        ),
        ambilight=television.ambilight,
        remote=remote,
        volume_step=active and bool(features & 1024),
        muted=muted if active and features & 8 and isinstance(muted, bool) else None,
        apps=apps,
        music=television.music_script is not None,
        youtube_link=television.youtube_player is not None,
    )


async def read_member_brightness(
    client: httpx.AsyncClient, members: list[str],
) -> dict[str, int | None]:
    readings = await asyncio.gather(*(read_entity(client, member) for member in members))
    return {
        member: light_state(attrs).brightness if member_state == "on" else None
        for member, (member_state, attrs) in zip(members, readings, strict=True)
    }


async def read_device(client: httpx.AsyncClient, device: DeviceConfig) -> DeviceState:
    state, attributes = await read_entity(client, device.entity_id)
    light = light_state(attributes) if device.entity_id.startswith("light.") else None
    if light is not None and device.brightness_members:
        light.member_brightness = await read_member_brightness(client, device.brightness_members)
    features = attributes.get("supported_features")
    vacuum_actions = [
        action
        for action, (mask, states, _) in VACUUM_ACTIONS.items()
        if type(features) is int and features & mask and state in states
    ] if device.vacuum_control and device.entity_id.startswith("vacuum.") else []
    return DeviceState(
        entity_id=device.entity_id,
        name=device.name,
        power_control=device.power_control,
        state=state,
        device_type=device.device_type,
        camera_controls=device.camera_control is not None,
        camera_live=device.camera_analysis is not None and device.camera_analysis.live_view,
        vacuum_actions=vacuum_actions,
        vacuum_mode=select_state(*await read_entity(client, device.vacuum_mode))
        if device.vacuum_control and device.vacuum_mode else None,
        energy_history=device.energy_sensor is not None,
        light=light,
        purifier=await read_purifier(client, device.purifier) if device.purifier else None,
        television=await read_television(client, device.television, state, attributes)
        if device.television else None,
    )


async def confirm(
    client: httpx.AsyncClient,
    device: DeviceConfig,
    matches: Callable[[DeviceState], bool],
) -> PowerResult:
    for attempt in range(5):
        if attempt:
            await asyncio.sleep(0.35)
        current = await read_device(client, device)
        if matches(current):
            return PowerResult(device=current, confirmed=True)
    return PowerResult(device=current, confirmed=False)


@router.get("/devices")
async def list_devices(response: Response) -> list[DeviceState]:
    config, token = load_config()
    response.headers["Cache-Control"] = "no-store"
    async with home_assistant_client(token) as client:
        return await asyncio.gather(*(read_device(client, device) for device in config.devices))


@router.get("/devices/{entity_id}/map")
async def vacuum_plan(entity_id: EntityId, response: Response) -> dict:
    return await _vacuum_map(entity_id, response, spatial=False)


@router.get("/devices/{entity_id}/map/spatial")
async def vacuum_spatial_plan(entity_id: EntityId, response: Response) -> dict:
    return await _vacuum_map(entity_id, response, spatial=True)


async def _vacuum_map(entity_id: EntityId, response: Response, *, spatial: bool) -> dict:
    config, token = load_config()
    device = configured_device(config, entity_id)
    sensors = map_sensors(device.entity_id)
    if not sensors:
        raise HTTPException(404, detail="map_unsupported")
    response.headers["Cache-Control"] = "private, no-store"
    async with home_assistant_client(token) as client:
        state, _ = await read_entity(client, sensors[3])
    if not state or state in {"unknown", "unavailable"}:
        raise HTTPException(503, detail="map_reference_missing")
    try:
        from ..xiaomi.maps import read_map, read_spatial_map
        from ..xiaomi.session import LoginRequired
    except ImportError:
        raise HTTPException(503, detail="map_dependency_missing") from None
    try:
        reader = read_spatial_map if spatial else read_map
        return await asyncio.to_thread(reader, device.entity_id, state)
    except LoginRequired:
        raise HTTPException(409, detail="xiaomi_login_required") from None
    except Exception:
        # Never expose signed URLs, account identifiers or upstream exception messages.
        raise HTTPException(502, detail="map_fetch_failed") from None


@router.get("/devices/{entity_id}/details")
async def device_info(entity_id: EntityId, response: Response) -> DeviceInfo:
    config, token = load_config()
    device = configured_device(config, entity_id)
    response.headers["Cache-Control"] = "no-store"
    async with home_assistant_client(token) as client:
        return await read_device_info(client, device)


async def read_map_metadata(client: httpx.AsyncClient, entity: str) -> MapSummary | None:
    sensors = map_sensors(entity)
    if not sensors:
        return None

    async def optional_state(sensor: str) -> str:
        try:
            return (await asyncio.wait_for(read_snapshot(client, sensor), timeout=1)).state
        except (HTTPException, TimeoutError):
            return ""

    return summarize(await asyncio.gather(*(optional_state(sensor) for sensor in sensors)))


async def read_device_info(client: httpx.AsyncClient, device: DeviceConfig) -> DeviceInfo:
    metadata, primary, *readings = await asyncio.gather(
        read_map_metadata(client, device.entity_id),
        read_snapshot(client, device.entity_id),
        *(read_snapshot(client, entry.entity_id) for entry in device.details),
    )
    light_attrs = primary.attributes if device.entity_id.startswith("light.") else {}
    return DeviceInfo(
        vacuum_map=metadata,
        state=primary.state,
        last_changed=primary.last_changed,
        last_updated=primary.last_updated,
        color_mode=optional_text(light_attrs.get("color_mode")),
        effect=optional_text(light_attrs.get("effect")),
        readings=[
            InfoReading(
                entity_id=entry.entity_id,
                name=entry.name,
                state=reading.state,
                unit=entry.unit or optional_text(reading.attributes.get("unit_of_measurement")),
            )
            for entry, reading in zip(device.details, readings, strict=True)
        ],
    )


def observed_power_state(device: DeviceState) -> str | None:
    if device.television is not None:
        return device.television.power.state
    return device.state


@router.post("/devices/{entity_id}/power")
async def set_power(entity_id: str, request: PowerRequest, connection: Request) -> PowerResult:
    config, token = load_config()
    device = configured_device(config, entity_id)
    monitor = configured_camera_monitor(entity_id, connection)
    if not monitor:
        return await apply_power(device, token, request.state)
    # Serialize commands per camera, including commands matching its cached state.
    # Hardware events can still be observed while the command is in flight.
    async with monitor.power_command_lock:
        revision = monitor.power_revision
        result = await apply_power(device, token, request.state)
        if result.confirmed and not await monitor.observe_power(request.state, revision):
            # Reconcile a confirmation that raced a newer hardware observation.
            revision = monitor.power_revision
            try:
                async with home_assistant_client(token) as client:
                    state, _ = await read_entity(client, entity_id)
            except HTTPException:
                state = None
            await monitor.observe_power(state, revision)
        return result


async def apply_power(
    device: DeviceConfig, token: str, target: Literal["on", "off"]
) -> PowerResult:
    domain = device.entity_id.split(".", 1)[0]
    if not device.power_control or domain not in {"light", "switch", "media_player"}:
        raise HTTPException(403, detail="power_not_allowed")
    async with (
        manual_device_control(device) as confirm_manual,
        home_assistant_client(token) as client,
    ):
        current = await read_device(client, device)
        state = observed_power_state(current)
        if state == target:
            confirm_manual(False)
            return PowerResult(device=current, confirmed=True)
        if state not in {"on", "off"}:
            raise HTTPException(409, detail="device_unavailable")
        if current.television is not None:
            power = current.television.power
            supported = power.can_turn_on if target == "on" else power.can_turn_off
            if not supported:
                raise HTTPException(422, detail="power_action_unsupported")
        await query(
            client, "POST", f"services/{domain}/turn_{target}",
            json={"entity_id": device.entity_id},
        )
        result = await confirm(
            client, device, lambda observed: observed_power_state(observed) == target,
        )
        confirm_manual(result.confirmed)
        return result


@router.post("/devices/{entity_id}/vacuum")
async def control_vacuum(entity_id: str, request: VacuumRequest) -> PowerResult:
    config, token = load_config()
    device = configured_device(config, entity_id)
    return await apply_vacuum(device, token, request)


async def apply_vacuum(device: DeviceConfig, token: str, request: VacuumRequest) -> PowerResult:
    if not device.vacuum_control or not device.entity_id.startswith("vacuum."):
        raise HTTPException(403, detail="vacuum_control_not_allowed")
    async with home_assistant_client(token) as client:
        current = await read_device(client, device)
        if current.state in {"unavailable", "unknown"}:
            raise HTTPException(409, detail="device_unavailable")
        if request.action not in current.vacuum_actions:
            raise HTTPException(422, detail="vacuum_action_unsupported")
        await query(
            client, "POST", f"services/vacuum/{request.action}",
            json={"entity_id": device.entity_id},
        )
        expected_states = VACUUM_ACTIONS[request.action][2]
        return await confirm(client, device, lambda observed: observed.state in expected_states)


@router.post("/devices/{entity_id}/light")
async def set_light(
    entity_id: str,
    request: Annotated[
        BrightnessRequest | RawBrightnessRequest | ColorRequest | TemperatureRequest
        | EffectRequest,
        Field(discriminator="kind"),
    ],
) -> PowerResult:
    config, token = load_config()
    device = configured_device(config, entity_id)
    return await apply_light(device, token, request)


async def apply_light(device: DeviceConfig, token: str, request: LightRequest) -> PowerResult:
    if not device.power_control or not device.entity_id.startswith("light."):
        raise HTTPException(403, detail="power_not_allowed")
    async with home_assistant_client(token) as client:
        current = await read_device(client, device)
        if current.state != "on" or current.light is None:
            raise HTTPException(409, detail="device_unavailable")
        light = current.light
        if isinstance(request, BrightnessRequest) and light.brightness_supported:
            key, attr = "brightness_pct", "brightness_pct"
        elif isinstance(request, RawBrightnessRequest) and light.brightness_supported:
            key, attr = "brightness", "brightness"
        elif isinstance(request, EffectRequest) and request.value in light.effects:
            key, attr = "effect", "effect"
        elif isinstance(request, ColorRequest) and light.rgb_supported:
            key, attr = "rgb_color", "rgb"
        elif (
            isinstance(request, TemperatureRequest)
            and light.min_kelvin is not None
            and light.max_kelvin is not None
            and light.min_kelvin <= request.value <= light.max_kelvin
        ):
            key, attr = "color_temp_kelvin", "kelvin"
        else:
            raise HTTPException(422, detail="light_setting_unsupported")
        await query(
            client, "POST", "services/light/turn_on",
            json={"entity_id": device.entity_id, key: request.value},
        )
        if isinstance(request, (RawBrightnessRequest, BrightnessRequest)):
            target = request.value
            if isinstance(request, BrightnessRequest):
                target = round(target * 255 / 100)
            return await confirm(
                client, device, lambda observed: brightness_matches(observed.light, target)
            )
        return await confirm(
            client, device,
            lambda observed: getattr(observed.light, attr, None) == request.value,
        )


def youtube_video_id(url: str) -> str:
    """Extract a video ID without fetching the submitted URL."""
    try:
        link = urlsplit(url.strip())
    except ValueError as exc:
        raise HTTPException(422, detail="invalid_youtube_link") from exc
    if link.scheme not in {"http", "https"}:
        raise HTTPException(422, detail="invalid_youtube_link")
    host = link.netloc.lower()
    parts = link.path.strip("/").split("/")
    candidate = ""
    if host == "youtu.be" and len(parts) == 1:
        candidate = parts[0]
    elif host in {"www.youtube.com", "youtube.com", "m.youtube.com", "music.youtube.com"}:
        if parts == ["watch"]:
            candidate = parse_qs(link.query).get("v", [""])[0]
        elif len(parts) == 2 and parts[0] in {"live", "shorts", "embed"}:
            candidate = parts[1]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{11}", candidate):
        raise HTTPException(422, detail="invalid_youtube_link")
    return candidate


@router.post("/devices/{entity_id}/television")
async def control_television(
    entity_id: EntityId,
    request: Annotated[
        VolumeCommand | MuteCommand | AppCommand | MusicCommand
        | RemoteCommand | YouTubeLinkCommand,
        Field(discriminator="action"),
    ],
) -> PowerResult:
    config, token = load_config()
    device = configured_device(config, entity_id)
    return await apply_tv(device, token, request)


async def apply_tv(device: DeviceConfig, token: str, request: TVRequest) -> PowerResult:
    settings = device.television
    if settings is None:
        raise HTTPException(403, detail="television_control_not_allowed")
    async with home_assistant_client(token) as client:
        current = await read_device(client, device)
        television = current.television
        if television is None:
            raise HTTPException(409, detail="device_unavailable")
        if isinstance(request, VolumeCommand) and television.volume_step:
            service = f"media_player/{request.action}"
            data = {"entity_id": device.entity_id}
        elif isinstance(request, MuteCommand) and television.muted is not None:
            service = "media_player/volume_mute"
            data = {"entity_id": device.entity_id, "is_volume_muted": request.muted}
        elif (
            isinstance(request, AppCommand) and settings.apps and request.option in television.apps
        ):
            service = "select/select_option"
            data = {"entity_id": settings.apps, "option": request.option}
        elif isinstance(request, RemoteCommand) and settings.remote and television.remote:
            service = "remote/send_command"
            data = {"entity_id": settings.remote, "command": REMOTE_KEYS[request.key]}
        elif isinstance(request, MusicCommand) and settings.music_script:
            service = f"script/{settings.music_script.partition('.')[2]}"
            data = {}
        elif isinstance(request, YouTubeLinkCommand) and settings.youtube_player:
            service = "media_player/play_media"
            data = {
                "entity_id": settings.youtube_player,
                "media_content_type": "video",
                "media_content_id": youtube_video_id(request.url),
            }
        else:
            raise HTTPException(422, detail="television_action_unsupported")
        try:
            await query(client, "POST", f"services/{service}", json=data, timeout=30.0)
        except HTTPException as exc:
            if exc.detail == "home_assistant_error":
                if isinstance(request, AppCommand):
                    raise HTTPException(502, detail="television_app_launch_failed") from exc
                if isinstance(request, YouTubeLinkCommand):
                    raise HTTPException(502, detail="television_youtube_play_failed") from exc
            raise
        if isinstance(request, MuteCommand):
            result = await confirm(
                client, device, lambda observed: observed.television is not None
                and observed.television.muted is request.muted,
            )
            result.accepted = True
            return result
        return PowerResult(device=current, confirmed=False, accepted=True)


@router.post("/devices/{entity_id}/purifier-mode")
async def set_purifier_mode(entity_id: str, request: ModeRequest) -> PowerResult:
    config, token = load_config()
    device = configured_device(config, entity_id)
    return await apply_purifier_mode(device, token, request)


async def select_purifier_mode(
    client: httpx.AsyncClient, purifier: PurifierConfig, option: str,
) -> None:
    await query(
        client, "POST", "services/select/select_option",
        json={"entity_id": purifier.mode, "option": option},
    )


async def apply_purifier_mode(
    device: DeviceConfig, token: str, request: ModeRequest
) -> PowerResult:
    if device.purifier is None or not device.power_control:
        raise HTTPException(403, detail="power_not_allowed")
    async with (
        manual_device_control(device) as confirm_manual,
        home_assistant_client(token) as client,
    ):
        current = await read_device(client, device)
        if current.state != "on" or current.purifier is None or current.purifier.mode is None:
            raise HTTPException(409, detail="device_unavailable")
        if request.mode not in current.purifier.options:
            raise HTTPException(422, detail="purifier_mode_unsupported")
        await select_purifier_mode(client, device.purifier, request.mode)
        result = await confirm(
            client, device,
            lambda observed: observed.purifier is not None
            and observed.purifier.mode == request.mode,
        )
        confirm_manual(result.confirmed)
        return result


async def write_purifier_level(client: httpx.AsyncClient, entity_id: NumberId, level: int) -> None:
    await query(
        client, "POST", "services/number/set_value",
        json={"entity_id": entity_id, "value": level},
    )


def purifier_is_manual(device: DeviceState) -> bool:
    return (
        device.state == "on"
        and device.purifier is not None
        and (device.purifier.mode or "").casefold() == "manual"
    )


@router.post("/devices/{entity_id}/purifier-level")
async def set_purifier_level(entity_id: str, request: PurifierLevelRequest) -> PowerResult:
    config, token = load_config()
    device = configured_device(config, entity_id)
    if device.purifier is None or not device.power_control:
        raise HTTPException(403, detail="power_not_allowed")
    options = device.purifier.automation
    if options is None or options.favorite_level is None:
        raise HTTPException(422, detail="purifier_level_unsupported")

    async with (
        manual_device_control(device) as confirm_manual,
        home_assistant_client(token) as client,
    ):
        current = await read_device(client, device)
        if not purifier_is_manual(current):
            raise HTTPException(409, detail="purifier_not_in_manual")
        await write_purifier_level(client, options.favorite_level, request.level)
        result = await confirm(
            client, device, lambda observed: purifier_is_manual(observed)
            and observed.purifier is not None
            and observed.purifier.speed is not None
            and observed.purifier.speed.level == request.level,
        )
        confirm_manual(result.confirmed)
        return result


@router.post("/devices/{entity_id}/vacuum-mode")
async def set_vacuum_mode(entity_id: str, request: ModeRequest) -> PowerResult:
    config, token = load_config()
    device = configured_device(config, entity_id)
    return await apply_vacuum_mode(device, token, request)


async def apply_vacuum_mode(device: DeviceConfig, token: str, request: ModeRequest) -> PowerResult:
    if not device.entity_id.startswith("vacuum.") or not device.vacuum_control:
        raise HTTPException(403, detail="vacuum_control_not_allowed")
    if not device.vacuum_mode:
        raise HTTPException(422, detail="vacuum_mode_unsupported")
    async with home_assistant_client(token) as client:
        current = await read_device(client, device)
        if current.state not in {"docked", "idle", "paused"} or (
            current.vacuum_mode is None or current.vacuum_mode.mode is None
        ):
            raise HTTPException(409, detail="vacuum_mode_unavailable")
        if request.mode not in current.vacuum_mode.options:
            raise HTTPException(422, detail="vacuum_mode_unsupported")
        await query(
            client, "POST", "services/select/select_option",
            json={"entity_id": device.vacuum_mode, "option": request.mode},
        )
        return await confirm(
            client, device,
            lambda observed: observed.vacuum_mode is not None
            and observed.vacuum_mode.mode == request.mode,
        )


def scene_device_id(device: DeviceConfig) -> str:
    return device.device_id or device.entity_id


def scene_devices(config: SmartHomeConfig) -> dict[str, DeviceConfig]:
    return {
        scene_device_id(device): device for device in config.devices
        if device.power_control and device.entity_id.startswith("light.")
    }


def open_scene_store(config: SmartHomeConfig) -> SceneStore:
    store = SceneStore(resolve_module_state_path(module_id="smart_home", file_name="home.sqlite3"))
    aliases = {device.entity_id: scene_device_id(device) for device in config.devices}
    definitions = {}
    for key, scene in config.scenes.items():
        data = scene.model_dump(exclude_none=True)
        data["lights"] = {
            aliases.get(eid, eid): value for eid, value in data["lights"].items()
        }
        definitions[key] = data
    store.initialize(definitions, allow_write=require_device_control)
    return store


@contextmanager
def scene_storage(config: SmartHomeConfig) -> Iterator[SceneStore]:
    try:
        yield open_scene_store(config)
    except SceneNotFound as exc:
        raise HTTPException(404, detail="scene_not_found") from exc
    except SceneConflict as exc:
        raise HTTPException(409, detail="scene_conflict") from exc
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise HTTPException(503, detail="scene_store_unavailable") from exc


def configured_scenes(config: SmartHomeConfig) -> list[tuple[StoredScene, SceneConfig]]:
    with scene_storage(config) as store:
        return [(row, SceneConfig.model_validate(row.definition)) for row in store.list()]


def scene_view(
    row: StoredScene, scene: SceneConfig, devices: dict[str, DeviceConfig], available: bool,
) -> SceneView:
    return SceneView(
        id=row.id,
        name=scene.name,
        description=scene.description,
        available=available,
        revision=row.revision,
        editable=not scene.entity_id,
        lights=[
            SceneLightView(
                entity_id=key, name=devices[key].name if key in devices else key, state=light.state,
                brightness=light.brightness,
                brightness_pct=(
                    brightness_percent(light.brightness)
                    if light.state == "on" and light.brightness is not None else None
                ),
                color_temp_kelvin=light.color_temp_kelvin,
            )
            for key, light in scene.lights.items()
        ],
    )


@router.get("/scenes")
async def scenes(response: Response) -> list[SceneView]:
    config = load_device_config()
    response.headers["Cache-Control"] = "no-store"
    devices = scene_devices(config)
    definitions = configured_scenes(config)
    native = [(row.id, scene.entity_id) for row, scene in definitions if scene.entity_id]
    available = {}
    if native:
        try:
            async with home_assistant_client(load_token()) as client:
                results = await asyncio.gather(
                    *(read_entity(client, eid) for _, eid in native), return_exceptions=True,
                )
        except HTTPException:
            results = []
        available = {
            key: isinstance(value, tuple) and value[0] != "unavailable"
            for (key, _), value in zip(native, results)
        }
    return [
        scene_view(
            row, scene, devices,
            available.get(row.id, False) if scene.entity_id else set(scene.lights) <= set(devices),
        )
        for row, scene in definitions
    ]


@router.get("/scenes/capabilities")
async def scene_capabilities(response: Response) -> list[SceneCapability]:
    config = load_device_config()
    response.headers["Cache-Control"] = "no-store"
    devices = scene_devices(config)
    try:
        async with home_assistant_client(load_token()) as client:
            results = await asyncio.gather(
                *(read_entity(client, d.entity_id) for d in devices.values()),
                return_exceptions=True,
            )
    except HTTPException:
        results = [None] * len(devices)
    capabilities = []
    for (key, device), observed in zip(devices.items(), results, strict=True):
        attributes = observed[1] if isinstance(observed, tuple) else {}
        light = light_state(attributes)
        capabilities.append(SceneCapability(
            entity_id=key, name=device.name, brightness=light.brightness_supported,
            color_temperature="color_temp" in (attributes.get("supported_color_modes") or []),
        ))
    return capabilities


@router.get("/scenes/export")
async def export_scenes(response: Response) -> dict[str, dict[str, object]]:
    response.headers["Cache-Control"] = "no-store"
    config = load_device_config()
    aliases = {scene_device_id(device): device.entity_id for device in config.devices}
    definitions = {}
    for row, scene in configured_scenes(config):
        data = scene.model_dump(exclude_none=True)
        data["lights"] = {aliases.get(key, key): value for key, value in data["lights"].items()}
        definitions[row.id] = data
    return {"scenes": definitions}


def editable_scene(request: SceneEdit, config: SmartHomeConfig) -> SceneConfig:
    if not request.lights.keys() <= scene_devices(config).keys():
        raise HTTPException(422, detail="scene_target_not_configured")
    return SceneConfig(name=request.name, description=request.description, lights=request.lights)


@router.post("/scenes", status_code=201)
async def create_scene(request: SceneCreate) -> SceneView:
    config = load_device_config()
    scene = editable_scene(request, config)
    with scene_storage(config) as store:
        row = store.create(request.id, scene.model_dump(exclude_none=True))
    return scene_view(row, scene, scene_devices(config), True)


@router.put("/scenes/{scene_id}")
async def update_scene(scene_id: SceneKey, request: SceneUpdate) -> SceneView:
    config = load_device_config()
    scene = editable_scene(request, config)
    with scene_storage(config) as store:
        current = store.get(scene_id)
        if current is None:
            raise SceneNotFound(scene_id)
        if current.definition.get("entity_id"):
            raise HTTPException(409, detail="native_scene_read_only")
        row = store.update(scene_id, request.revision, scene.model_dump(exclude_none=True))
    return scene_view(row, scene, scene_devices(config), True)


@router.delete("/scenes/{scene_id}", status_code=204)
async def delete_scene(scene_id: SceneKey, revision: Annotated[int, Query(ge=1)]) -> Response:
    config = load_device_config()
    with scene_storage(config) as store:
        store.delete(scene_id, revision)
    return Response(status_code=204)


@router.post("/scenes/{scene_id}/activate")
async def activate_scene(scene_id: SceneKey) -> dict[str, bool | int]:
    return await run_scene(scene_id)


async def run_scene(scene_id: str) -> dict[str, bool | int]:
    require_device_control()
    config, token = load_config()
    with scene_storage(config) as store:
        row = store.get(scene_id)
        if row is None:
            raise SceneNotFound(scene_id)
        scene = SceneConfig.model_validate(row.definition)
    return await apply_scene(config, token, scene)


async def confirm_scene_light(
    client: httpx.AsyncClient, device: DeviceConfig, target: SceneLight,
) -> bool:
    for retry in range(3):
        if retry:
            await asyncio.sleep(.2)
        try:
            power, attributes = await read_entity(client, device.entity_id)
            if power != target.state:
                continue
            if power == "off":
                return True
            light = light_state(attributes)
            if target.brightness is not None and device.brightness_members:
                light.member_brightness = await read_member_brightness(
                    client, device.brightness_members,
                )
        except HTTPException:
            return False
        if target.brightness is not None and not brightness_matches(light, target.brightness):
            continue
        kelvin = light.kelvin
        if target.color_temp_kelvin is None or (
            kelvin is not None and abs(kelvin - target.color_temp_kelvin) <= 25
        ):
            return True
    return False


async def apply_scene(
    config: SmartHomeConfig, token: str, scene: SceneConfig
) -> dict[str, bool | int]:
    """Apply the scene through the current device adapter and verify observable state."""
    async with home_assistant_client(token) as client:
        if scene.entity_id:
            state, _ = await read_entity(client, scene.entity_id)
            if state == "unavailable":
                raise HTTPException(409, detail="scene_unavailable")
            await query(
                client, "POST", "services/scene/turn_on", json={"entity_id": scene.entity_id}
            )
            return {"accepted": True}

        devices = scene_devices(config)
        if not scene.lights.keys() <= devices.keys():
            raise HTTPException(403, detail="scene_not_allowed")
        await query(client, "POST", "services/scene/apply", json={
            "entities": {
                devices[key].entity_id: light.model_dump(exclude_none=True)
                for key, light in scene.lights.items()
            }
        })
        matches = await asyncio.gather(*(
            confirm_scene_light(client, devices[key], light) for key, light in scene.lights.items()
        ))
        return {
            "accepted": True, "confirmed": all(matches), "confirmed_targets": sum(matches),
            "total_targets": len(matches),
        }


def camera_settings(device: DeviceConfig) -> CameraControlConfig:
    if device.camera_control is None:
        raise HTTPException(404, detail="camera_control_not_configured")
    return device.camera_control


@router.get("/devices/{entity_id}/camera-control")
async def camera_control_state(entity_id: EntityId, response: Response) -> CameraControlState:
    config, token = load_config()
    settings = camera_settings(configured_device(config, entity_id))
    response.headers["Cache-Control"] = "private, no-store"
    async with home_assistant_client(token) as client:
        return await read_camera_controls(client, entity_id, settings, read_entity)


@router.post("/devices/{entity_id}/camera-control")
async def control_camera(
    entity_id: EntityId, request: CameraCommand, http: Request,
) -> CameraControlResult:
    live = configured_live_camera(entity_id, http)
    with live.manual_command() if live else nullcontext():
        config, token = load_config()
        settings = camera_settings(configured_device(config, entity_id))
        async with home_assistant_client(token) as client:
            current = await read_camera_controls(client, entity_id, settings, read_entity)
            service, data, matches = plan_camera_command(settings, current, request)
            await query(client, "POST", f"services/{service}", json=data)
            for attempt in range(5):
                if attempt:
                    await asyncio.sleep(0.35)
                current = await read_camera_controls(client, entity_id, settings, read_entity)
                if matches(current):
                    return CameraControlResult(state=current, confirmed=True)
            return CameraControlResult(state=current, confirmed=False)


@router.get("/devices/{entity_id}/camera-analysis", response_model_exclude={"image"})
async def camera_analysis_state(
    entity_id: EntityId, request: Request, response: Response,
) -> CameraAnalysisView:
    monitors = getattr(request.app.state, "smart_life_camera_monitors", {})
    monitor = monitors.get(entity_id)
    if monitor is None:
        raise HTTPException(404, detail="camera_analysis_not_configured")
    response.headers["Cache-Control"] = "private, no-store"
    return monitor.view



@router.get("/devices/{entity_id}/camera-analysis/frame")
async def camera_analysis_frame(
    entity_id: EntityId, captured_at: datetime, request: Request,
) -> Response:
    monitors = getattr(request.app.state, "smart_life_camera_monitors", {})
    monitor = monitors.get(entity_id)
    view = monitor.view if monitor is not None else None
    if view is None or view.image is None or view.captured_at != captured_at:
        raise HTTPException(404, detail="camera_frame_unavailable")
    return Response(
        base64.b64decode(view.image), media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store"},
    )


def configured_camera_monitor(entity_id: str, request: Request) -> CameraMonitor | None:
    monitors = getattr(request.app.state, "smart_life_camera_monitors", {})
    return monitors.get(entity_id)


def configured_live_camera(entity_id: str, request: Request) -> CameraLive | None:
    monitor = configured_camera_monitor(entity_id, request)
    return monitor.live if monitor else None


async def powered_camera_live(
    entity_id: str, request: Request, allow_unknown: bool = False,
) -> CameraLive:
    live = configured_live_camera(entity_id, request)
    if live is None:
        raise HTTPException(404, detail="camera_live_not_configured")
    _, token = load_config()
    async with home_assistant_client(token) as client:
        power, _ = await read_entity(client, entity_id)
    if power != "on" and not (allow_unknown and power in {"unknown", "unavailable"}):
        raise HTTPException(409, detail="camera_control_unavailable")
    return live


class CameraPreviewState(BaseModel):
    entity_id: str
    active: bool
    available: bool | None
    enabled: bool | None
    streaming: bool
    frame_age_seconds: float | None
    managed: bool
    reason: str


def preview_states(monitors: dict[str, CameraMonitor]) -> list[CameraPreviewState]:
    result = []
    for entity_id, monitor in monitors.items():
        if monitor.live is None:
            continue
        power = monitor.power_state
        age = monitor.live.preview_frame_age if power == "on" else None
        streaming = age is not None and age < PREVIEW_FRESH_SECONDS
        active = power == "on" and monitor.live.preview_active
        available = True if streaming or power in {"on", "off"} else None
        if power == "unavailable" and not streaming:
            available = False
        reason = (
            "live" if streaming else "powered_off" if power == "off" else
            "unavailable" if available is False else "frame_expired" if age is not None else
            "starting" if power == "on" else "unknown"
        )
        result.append(CameraPreviewState(
            entity_id=entity_id,
            active=active,
            available=available,
            enabled=power == "on" if power in {"on", "off"} else None,
            streaming=streaming,
            frame_age_seconds=age,
            managed=monitor.auto_preview, reason=reason,
        ))
    return result


@router.get("/camera-previews")
async def camera_previews(request: Request, response: Response) -> list[CameraPreviewState]:
    """Read shared in-process previews without contacting Home Assistant or devices."""
    response.headers["Cache-Control"] = "private, no-store"
    monitors = getattr(request.app.state, "smart_life_camera_monitors", {})
    return preview_states(monitors)


async def camera_preview_snapshots(
    monitors: dict[str, CameraMonitor],
) -> AsyncIterator[list[dict] | None]:
    previous = None
    clock = asyncio.get_running_loop().time
    heartbeat = clock() + 15
    while True:
        events = [monitor.preview_status_event for monitor in monitors.values()
                  if monitor.live is not None]
        states = preview_states(monitors)
        signature = [state.model_dump(exclude={"frame_age_seconds"}) for state in states]
        if signature != previous:
            previous = signature
            heartbeat = clock() + 15
            yield [state.model_dump() for state in states]
        if clock() >= heartbeat:
            heartbeat = clock() + 15
            yield None
        # Detect stale frames even if the camera process stays alive.
        freshness = min((PREVIEW_FRESH_SECONDS - state.frame_age_seconds for state in states
                         if state.streaming and state.frame_age_seconds is not None), default=15.0)
        delay = max(0.01, min(freshness, heartbeat - clock()))
        tasks = [asyncio.create_task(event.wait()) for event in events]
        try:
            if tasks:
                await asyncio.wait(tasks, timeout=delay, return_when=asyncio.FIRST_COMPLETED)
            else:
                await asyncio.sleep(delay)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


async def camera_preview_events(monitors: dict[str, CameraMonitor]) -> AsyncIterator[str]:
    async with aclosing(camera_preview_snapshots(monitors)) as states:
        async for state in states:
            yield ": keepalive\n\n" if state is None else "data: " + json.dumps(state) + "\n\n"


@router.websocket("/camera-previews/ws")
async def camera_preview_socket(websocket: WebSocket) -> None:
    monitors = getattr(websocket.app.state, "smart_life_camera_monitors", {})
    await websocket.accept()

    async def send() -> None:
        async with aclosing(camera_preview_snapshots(monitors)) as snapshots:
            async for snapshot in snapshots:
                if snapshot is not None:
                    await websocket.send_json(snapshot)

    async def receive() -> None:
        async for _ in websocket.iter_text():
            pass

    tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@router.get("/camera-previews/events")
async def camera_preview_updates(request: Request) -> StreamingResponse:
    monitors = getattr(request.app.state, "smart_life_camera_monitors", {})
    return StreamingResponse(
        camera_preview_events(monitors), media_type="text/event-stream",
        headers={"Cache-Control": "private, no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/devices/{entity_id}/camera-analysis/live")
async def camera_live_view(
    entity_id: EntityId, request: Request, existing_only: bool = False,
) -> StreamingResponse:
    if existing_only:
        monitor = configured_camera_monitor(entity_id, request)
        live = monitor.live if monitor else None
        if live is None or not live.preview_active:
            raise HTTPException(409, detail="camera_preview_inactive")
        # Existing viewers use only the monitor's confirmed cached power state.
        if monitor.power_state != "on":
            raise HTTPException(409, detail="camera_control_unavailable")
        age = live.preview_frame_age
        if age is None or age >= PREVIEW_FRESH_SECONDS:
            raise HTTPException(409, detail="camera_preview_inactive")
        stream = live.stream(existing_only=True)
    else:
        # Explicit preview requests may try the configured local stream when HA
        # cannot establish power state. A reported OFF still prevents opening it.
        live = await powered_camera_live(entity_id, request, True)
        stream = live.stream()
    first = await anext(stream, None)
    if first is None:
        if existing_only:
            raise HTTPException(409, detail="camera_preview_inactive")
        raise HTTPException(503, detail="camera_stream_unavailable")

    async def close_stream() -> None:
        await stream.aclose()

    async def frames() -> AsyncIterator[bytes]:
        yield first
        async for frame in stream:
            yield frame

    return StreamingResponse(
        frames(), background=BackgroundTask(close_stream),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "private, no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/devices/{entity_id}/camera-analysis/follow")
async def camera_follow(
    entity_id: EntityId, request: Request, body: FollowSample | FollowStop,
) -> dict[str, str | int | None]:
    live = configured_live_camera(entity_id, request)
    if not live:
        raise HTTPException(404, detail="camera_live_not_configured")
    if isinstance(body, FollowStop):
        live.stop_follow(body.stop)
        return {"token": None}
    if live.manual_commands:
        raise HTTPException(409, detail="camera_follow_preempted")
    if body.token is None:
        revision = live.manual_revision
        # Never change on-camera tracking settings to obtain control.
        config, token = load_config()
        settings = configured_device(config, entity_id).camera_control
        if settings:
            async with home_assistant_client(token) as client:
                current = await read_camera_controls(client, entity_id, settings, read_entity)
            if (
                not current.camera_on
                or current.patrol is not False
                or current.human_tracking is not False
            ):
                raise HTTPException(409, detail="camera_follow_conflict")
        else:
            await powered_camera_live(entity_id, request)
        if live.manual_commands or live.manual_revision != revision:
            raise HTTPException(409, detail="camera_follow_preempted")
    try:
        return await live.follow(body)
    except (OSError, TimeoutError, ValueError):
        if body.token is not None:
            live.stop_follow(body.token)
        raise HTTPException(409, detail="camera_follow_unavailable") from None


@router.post("/devices/{entity_id}/camera-analysis/move")
async def camera_move(
    entity_id: EntityId, request: Request, movement: CameraMovement,
) -> dict[str, bool]:
    live = configured_live_camera(entity_id, request)
    with live.manual_command() if live else nullcontext():
        live = await powered_camera_live(entity_id, request)
        try:
            await live.move(movement.direction, capture_process)
        except (OSError, TimeoutError, ValueError):
            raise HTTPException(502, detail="camera_movement_unavailable") from None
        return {"accepted": True}


@router.get("/events")
async def events() -> StreamingResponse:
    config, token = load_config()
    entities = set()
    for device in config.devices:
        entities.add(device.entity_id)
        entities.update(device.brightness_members)
        if device.purifier:
            entities.add(device.purifier.mode)
            entities.update(device.purifier.sensors.values())
            if options := device.purifier.automation:
                entities.update(filter(None, (options.favorite_level, options.rpm)))
        if device.vacuum_mode:
            entities.add(device.vacuum_mode)
        if device.television:
            entities.update(
                entity for entity in (device.television.apps, device.television.remote) if entity
            )
    entities.update(
        scene.entity_id for _, scene in configured_scenes(config) if scene.entity_id
    )
    return StreamingResponse(
        state_changes(token, sorted(entities)), media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


def event_points(rows: list[dict], start: datetime, end: datetime) -> list[HistoryPoint]:
    timestamps = set()
    for row in rows:
        try:
            event_time = datetime.fromisoformat(row["state"])
        except (ValueError, TypeError):
            continue
        if event_time.tzinfo and start <= event_time <= end:
            timestamps.add(event_time)
    return [HistoryPoint(at=timestamp, state="detected") for timestamp in sorted(timestamps)]


@router.get("/history", response_model_exclude_none=True)
async def history(
    response: Response,
    device_id: EntityId,
    period: Annotated[Literal["24h", "7d"], Query(alias="range")] = "24h",
) -> list[HistorySeries]:
    config, token = load_config()
    device = configured_device(config, device_id)
    targets = {device.entity_id: "state"}
    if device.purifier:
        targets.update({device.purifier.mode: "mode"})
        targets.update({entity: metric for metric, entity in device.purifier.sensors.items()})
    if device.vacuum_mode:
        targets[device.vacuum_mode] = "mode"
    details = {entry.entity_id: entry for entry in device.details if entry.history}
    for entity_id in details:
        targets.setdefault(entity_id, "event" if entity_id.startswith("event.") else "reading")
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=1 if period == "24h" else 7)
    async with home_assistant_client(token) as client:
        result = await query(
            client, "GET", f"history/period/{start.isoformat()}",
            params={
                "filter_entity_id": ",".join(targets),
                "end_time": end.isoformat(),
                "minimal_response": "true",
                "no_attributes": "true",
                "skip_initial_state": "true",
            },
        )
    response.headers["Cache-Control"] = "no-store"
    try:
        series = []
        for group in result.json():
            if not group or group[0].get("entity_id") not in targets:
                continue
            entity_id = group[0]["entity_id"]
            kind = targets[entity_id]
            entry = details.get(entity_id) if kind in {"event", "reading"} else None
            points = event_points(group, start, end) if kind == "event" else [
                HistoryPoint(at=row["last_changed"], state=row["state"]) for row in group
            ]
            series.append(HistorySeries(
                kind=kind, points=points, label=entry.name if entry else None,
                unit=entry.unit if entry else None, chart=entry.chart if entry else None,
            ))
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(502, detail="home_assistant_error") from exc

    if device.energy_sensor:
        try:
            samples = await daily_energy(token, device.energy_sensor, start, end)
        except HomeAssistantSocketError:
            samples = []
        points = []
        for row in samples:
            if isinstance(row, dict) and isinstance(row.get("change"), (int, float)):
                change, at = row["change"], row.get("start")
                if isinstance(at, (int, float)) and math.isfinite(at) and math.isfinite(change):
                    points.append(HistoryPoint(
                        at=datetime.fromtimestamp(at / 1000, timezone.utc), state=str(change),
                    ))
        series.append(HistorySeries(kind="daily_energy", points=points, unit="kWh", chart=True))
    return series
