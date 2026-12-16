"""Typed Smart Life rules, observations and execution records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StrictBool,
    StrictInt,
    model_validator,
)

DeviceId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_.-]{0,127}$")]
RuleId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
SceneKey = Annotated[str, Field(pattern=r"^[a-z0-9_]{1,60}$")]
Capability = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.]{0,63}$")]
Scalar = Annotated[str, Field(max_length=128)] | StrictBool | StrictInt | FiniteFloat
PURIFIER_LEVEL_MIN = 0
PURIFIER_LEVEL_MAX = 14
Level = Annotated[int, Field(ge=PURIFIER_LEVEL_MIN, le=PURIFIER_LEVEL_MAX)]
Mode = Literal["auto", "manual", "sleep"]
RunStatus = Literal[
    "pending", "applying", "boosting", "restoring", "succeeded", "cancelled", "failed"
]

ACTIVE_STATUSES = frozenset({"pending", "applying", "boosting", "restoring"})


class AutomationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TriggerSource(AutomationModel):
    device_id: DeviceId
    max_age_seconds: Annotated[int, Field(ge=1, le=300)] = 20


class StateChange(TriggerSource):
    type: Literal["state_change"]
    capability: Capability
    to: Scalar
    from_value: Scalar | None = None


class RpmFall(TriggerSource):
    type: Literal["rpm_fall"]
    high: Annotated[int, Field(ge=1, le=20000)]
    low: Annotated[int, Field(ge=0, le=20000)]
    stable_seconds: Annotated[FiniteFloat, Field(ge=0, le=60)] = 5

    @model_validator(mode="after")
    def check_thresholds(self) -> RpmFall:
        if self.low >= self.high:
            raise ValueError("The low RPM threshold must be below the high threshold")
        return self


class SceneAction(AutomationModel):
    type: Literal["scene"]
    scene_id: SceneKey


class PurifierBoost(AutomationModel):
    type: Literal["purifier_boost"]
    device_id: DeviceId
    level: Level = 14
    duration_seconds: Annotated[int, Field(ge=1, le=300)] = 60


Trigger = Annotated[StateChange | RpmFall, Field(discriminator="type")]
Action = Annotated[SceneAction | PurifierBoost, Field(discriminator="type")]


class AutomationRule(AutomationModel):
    id: RuleId
    name: Annotated[str, Field(min_length=1, max_length=100)]
    revision: Annotated[int, Field(ge=1)] = 1
    enabled: bool = False
    trigger: Trigger
    action: Action

    @model_validator(mode="after")
    def check_action_target(self) -> AutomationRule:
        if isinstance(self.action, PurifierBoost) and (
            not isinstance(self.trigger, RpmFall)
            or self.trigger.device_id != self.action.device_id
        ):
            raise ValueError("A purifier boost requires an RPM trigger for the same purifier")
        return self


class Observation(AutomationModel):
    device_id: DeviceId
    capability: Capability
    value: Scalar | None
    observed_at: AwareDatetime
    source: Annotated[str, Field(min_length=1, max_length=64)] = "unknown"
    available: bool = True
    power: bool | None = None
    mode: Mode | None = None
    favorite_level: Level | None = None


class PurifierState(AutomationModel):
    power: bool
    mode: Mode
    level: Level
    rpm: Annotated[int, Field(ge=0, le=20000)] | None = None


@dataclass(frozen=True)
class RuleMemory:
    observed_at: datetime | None = None
    value: Scalar | None = None
    high_since: datetime | None = None
    low_since: datetime | None = None
    armed: bool = False


class Decision(AutomationModel):
    triggered: bool = False
    reason: str
    observed_at: AwareDatetime | None = None
    age_seconds: float | None = None
    source: str | None = None
    run_id: str | None = None


class RunRecord(AutomationModel):
    id: str
    rule_id: RuleId
    revision: int
    trigger_key: str
    device_id: DeviceId | None = None
    status: RunStatus = "pending"
    started_at: AwareDatetime
    updated_at: AwareDatetime
    deadline: AwareDatetime | None = None
    original_level: Level | None = None
    restore_level_requested: bool = False
    restore_interrupted: bool | None = None
    boost_level: Level | None = None
    confirmed: bool | None = None
    restored: bool | None = None
    confirmed_at: AwareDatetime | None = None
    reason: str
    source: str | None = None
    observation_age_seconds: float | None = None
    error: str | None = None
