"""Camera presets and automatic movement exposed by Xiaomi Home."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

PresetId = Annotated[int, Field(strict=True, ge=0, le=64)]
PatrolMode = Literal["Panoramic Cruise", "Fixed Point Cruise"]
PATROL_MODES: tuple[PatrolMode, ...] = ("Panoramic Cruise", "Fixed Point Cruise")
RecordingMode = Literal["No Record", "Motion Record", "All Record"]
RECORDING_MODES: tuple[RecordingMode, ...] = ("No Record", "Motion Record", "All Record")
SelectId = Annotated[str, Field(pattern=r"^select\.[a-z0-9_]+$")]
SwitchId = Annotated[str, Field(pattern=r"^switch\.[a-z0-9_]+$")]
ReadEntity = Callable[[httpx.AsyncClient, str], Awaitable[tuple[str, dict]]]


class CameraControlConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    presets: Annotated[str, Field(pattern=r"^text\.[a-z0-9_]+$")]
    active_preset: Annotated[str, Field(pattern=r"^number\.[a-z0-9_]+$")]
    patrol: SwitchId
    patrol_mode: SelectId
    human_tracking: SwitchId
    recording_mode: SelectId | None = None


class CameraPreset(BaseModel):
    id: PresetId
    name: str | None = None


class CameraControlState(BaseModel):
    camera_on: bool
    presets: list[CameraPreset]
    active_preset: int | None
    preset_available: bool
    patrol: bool | None
    patrol_mode: PatrolMode | None
    patrol_modes: list[PatrolMode]
    human_tracking: bool | None
    recording_mode: RecordingMode | None = None
    recording_modes: list[RecordingMode] = Field(default_factory=list)


class CameraControlResult(BaseModel):
    state: CameraControlState
    confirmed: bool


class _CameraCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PositionCommand(_CameraCommand):
    action: Literal["preset"]
    position: PresetId


class PatrolCommand(_CameraCommand):
    action: Literal["patrol"]
    enabled: Annotated[bool, Field(strict=True)]


class TrackingCommand(_CameraCommand):
    action: Literal["human_tracking"]
    enabled: Annotated[bool, Field(strict=True)]


class PatrolModeCommand(_CameraCommand):
    action: Literal["patrol_mode"]
    mode: PatrolMode


class RecordingModeCommand(_CameraCommand):
    action: Literal["recording_mode"]
    mode: RecordingMode


CameraCommand = Annotated[
    PositionCommand | PatrolCommand | TrackingCommand | PatrolModeCommand | RecordingModeCommand,
    Field(discriminator="action"),
]


def _saved_positions(raw: str) -> list[CameraPreset]:
    if len(raw) > 16_384:
        return []
    try:
        values = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(values, list):
        return []

    positions: dict[int, CameraPreset] = {}
    for value in values:
        if not isinstance(value, dict):
            continue
        index = value.get("idx")
        if type(index) is int and 0 <= index <= 64 and index not in positions:
            name = value.get("name")
            positions[index] = CameraPreset(
                id=index,
                name=(name.strip()[:100] or None) if isinstance(name, str) else None,
            )
    return list(positions.values())


def _reported_position(raw: str) -> int | None:
    try:
        value = float(raw)
    except ValueError:
        return None
    return int(value) if 0 <= value <= 64 and value.is_integer() else None


def _switch_state(value: str) -> bool | None:
    return {"on": True, "off": False}.get(value)


async def read_camera_controls(
    client: httpx.AsyncClient,
    entity_id: str,
    config: CameraControlConfig,
    read: ReadEntity,
) -> CameraControlState:
    ids = [
        entity_id, config.presets, config.active_preset, config.patrol,
        config.patrol_mode, config.human_tracking,
    ]
    if config.recording_mode:
        ids.append(config.recording_mode)
    power, saved, active, patrol, mode, tracking, *recording = await asyncio.gather(
        *(read(client, id_) for id_ in ids)
    )
    recording_value, recording_attrs = recording[0] if recording else ("", {})
    recording_options = recording_attrs.get("options")
    recording_modes = [
        item for item in RECORDING_MODES
        if isinstance(recording_options, list) and item in recording_options
    ]
    presets = _saved_positions(saved[0])
    position = _reported_position(active[0])
    options = mode[1].get("options")
    patrol_modes = [item for item in PATROL_MODES if isinstance(options, list) and item in options]
    return CameraControlState(
        camera_on=power[0] == "on",
        presets=presets,
        active_preset=position if any(item.id == position for item in presets) else None,
        preset_available=position is not None,
        patrol=_switch_state(patrol[0]),
        patrol_mode=next((item for item in patrol_modes if item == mode[0]), None),
        patrol_modes=patrol_modes,
        human_tracking=_switch_state(tracking[0]),
        recording_mode=next((item for item in recording_modes if item == recording_value), None),
        recording_modes=recording_modes,
    )


def plan_camera_command(
    config: CameraControlConfig,
    current: CameraControlState,
    command: CameraCommand,
) -> tuple[str, dict, Callable[[CameraControlState], bool]]:
    if not current.camera_on:
        raise HTTPException(409, detail="camera_control_unavailable")
    if isinstance(command, PositionCommand):
        if not current.preset_available:
            raise HTTPException(409, detail="camera_control_unavailable")
        if all(item.id != command.position for item in current.presets):
            raise HTTPException(422, detail="camera_position_unsupported")
        return (
            "number/set_value",
            {"entity_id": config.active_preset, "value": command.position},
            lambda state: state.active_preset == command.position,
        )
    if isinstance(command, PatrolModeCommand):
        if command.mode not in current.patrol_modes:
            raise HTTPException(422, detail="camera_patrol_mode_unsupported")
        return (
            "select/select_option",
            {"entity_id": config.patrol_mode, "option": command.mode},
            lambda state: state.patrol_mode == command.mode,
        )

    if isinstance(command, RecordingModeCommand):
        if config.recording_mode is None or command.mode not in current.recording_modes:
            raise HTTPException(422, detail="camera_recording_mode_unsupported")
        return (
            "select/select_option",
            {"entity_id": config.recording_mode, "option": command.mode},
            lambda state: state.recording_mode == command.mode,
        )

    patrol = isinstance(command, PatrolCommand)
    if (current.patrol if patrol else current.human_tracking) is None:
        raise HTTPException(409, detail="camera_control_unavailable")
    return (
        "switch/turn_on" if command.enabled else "switch/turn_off",
        {"entity_id": config.patrol if patrol else config.human_tracking},
        lambda state: (state.patrol if patrol else state.human_tracking) is command.enabled,
    )
