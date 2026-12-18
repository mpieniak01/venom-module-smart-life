"""Normalize signed Life Dashboard Health Connect payloads for the activity store."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter

from .activity_store import ActivityRecord

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
Quantity = Annotated[float, Field(strict=True, ge=0, le=2**53 - 1)]
Identifier = Annotated[str, Field(min_length=1, max_length=256)]
Seconds = Annotated[int, Field(strict=True, ge=0, le=31 * 86400)]
_SLEEPING = {"sleeping", "light", "deep", "rem"}
_STAGES = _SLEEPING | {"awake", "awake_in_bed", "out_of_bed"}
_INTERVAL_METRICS = {
    "steps": ("steps_sample", "count"),
    "distance": ("distance_sample", "meters"),
    "active_calories": ("active_calories_sample", "calories"),
    "total_calories": ("total_calories_sample", "calories"),
    "floors_climbed": ("floors_climbed_sample", "floors"),
    "elevation_gained": ("elevation_gained_sample", "meters"),
}
_POINT_METRICS = {
    "speed": ("speed", "meters_per_second"),
    "steps_cadence": ("steps_cadence", "steps_per_minute"),
    "cycling_pedaling_cadence": ("cycling_pedaling_cadence", "rpm"),
    "power": ("power", "watts"),
    "resting_heart_rate": ("resting_heart_rate", "bpm"),
    "heart_rate_variability": ("heart_rate_variability", "heart_rate_variability_millis"),
    "respiratory_rate": ("respiratory_rate", "rate"),
    "weight": ("weight", "kilograms"),
    "height": ("height", "meters"),
    "body_fat": ("body_fat", "percentage"),
    "lean_body_mass": ("lean_body_mass", "kilograms"),
    "bone_mass": ("bone_mass", "kilograms"),
    "body_water_mass": ("body_water_mass", "kilograms"),
    "body_temperature": ("body_temperature", "celsius"),
    "skin_temperature": ("skin_temperature_delta", "delta_celsius"),
    "basal_metabolic_rate": ("basal_metabolic_rate", "kilocalories_per_day"),
    "vo2_max": ("vo2_max", "vo2_ml_per_min_per_kg"),
    "blood_pressure": ("blood_pressure", "systolic"),
    "blood_glucose": ("blood_glucose", "mmol_per_liter"),
}
_RESEARCH_DETAILS = {"blood_pressure": "diastolic", "skin_temperature": "baseline_celsius"}
_MEASUREMENT = TypeAdapter(Annotated[float, Field(strict=True, ge=-(2**53 - 1), le=2**53 - 1)])
_RAW_METRICS = {
    "sleep": "sleep",
    "heart_rate": "heart_rate",
    "oxygen_saturation": "spo2",
    "exercise": "workout",
    **{key: metric for key, (metric, _) in (_POINT_METRICS | _INTERVAL_METRICS).items()},
}


class _DailyTotal(BaseModel):
    day: date = Field(alias="date")
    steps: Annotated[int, Field(strict=True, ge=0, le=2**53 - 1)] | None = None
    distance_meters: Quantity | None = None
    active_calories: Quantity | None = None
    total_calories: Quantity | None = None
    floors_climbed: Quantity | None = None
    elevation_gained_meters: Quantity | None = None

    def metrics(self) -> dict[str, int | float | None]:
        return {
            "steps": self.steps,
            "distance": self.distance_meters,
            "active_calories": self.active_calories,
            "total_calories": self.total_calories,
            "floors_climbed": self.floors_climbed,
            "elevation_gained": self.elevation_gained_meters,
        }


class _RawRecord(BaseModel):
    uuid: Identifier
    source: Identifier | None = None


class _Point(_RawRecord):
    time: AwareDatetime


class _Interval(_RawRecord):
    start_time: AwareDatetime
    end_time: AwareDatetime


class _HeartRate(_Point):
    bpm: Annotated[int, Field(strict=True, ge=1, le=1000)]


class _OxygenSaturation(_Point):
    percentage: Annotated[float, Field(strict=True, ge=0, le=100)]


class _SleepStage(BaseModel):
    start_time: AwareDatetime
    end_time: AwareDatetime
    stage: Annotated[str, Field(max_length=32)]


class _Sleep(_RawRecord):
    session_end_time: AwareDatetime
    duration_seconds: Seconds
    stages: Annotated[list[_SleepStage], Field(max_length=4096)] = Field(default_factory=list)


class _Exercise(_Interval):
    duration_seconds: Seconds
    type: Annotated[str, Field(min_length=1, max_length=80)]
    name: Annotated[str, Field(max_length=100)] | None = None
    title: Annotated[str, Field(max_length=512)] | None = None
    meters: Quantity | None = None
    kcal: Quantity | None = None


def _array(data: dict[str, Any], key: str) -> list[Any]:
    items = data.get(key, [])
    if not isinstance(items, list):
        raise ValueError("Invalid measurement array")
    return items


class _Deletion(BaseModel):
    type: Identifier
    uuid: Identifier


class _Payload(BaseModel):
    source: Literal["health_connect"]
    timestamp: AwareDatetime
    timezone: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    sequence: Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
    daily_totals: Annotated[list[_DailyTotal], Field(max_length=400)] = Field(default_factory=list)
    sleep: list[_Sleep] = Field(default_factory=list)
    heart_rate: list[_HeartRate] = Field(default_factory=list)
    oxygen_saturation: list[_OxygenSaturation] = Field(default_factory=list)
    exercise: list[_Exercise] = Field(default_factory=list)
    deleted_records: list[_Deletion] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SyncBatch:
    generation: int
    sequence: int
    revision: int
    records: list[ActivityRecord]
    deleted: list[tuple[str, str]]
    data: dict[str, Any]


def _sleep_details(item: _Sleep) -> tuple[datetime, float | None, list[dict[str, str]]]:
    end = item.session_end_time.astimezone(UTC)
    start = end - timedelta(seconds=item.duration_seconds)
    if not item.stages:
        return start, item.duration_seconds / 60, []

    stages = []
    asleep_seconds = 0.0
    has_known_stage = False
    cursor = start
    for stage in sorted(item.stages, key=lambda value: value.start_time):
        left = max(cursor, stage.start_time.astimezone(UTC))
        right = min(end, stage.end_time.astimezone(UTC))
        if left >= right:
            continue
        name = stage.stage if stage.stage in _STAGES else "unknown"
        cursor = right
        stages.append({"start": left.isoformat(), "end": right.isoformat(), "stage": name})
        has_known_stage |= name != "unknown"
        if name in _SLEEPING:
            asleep_seconds += (right - left).total_seconds()
    return start, asleep_seconds / 60 if has_known_stage else None, stages


def _log_heart_delivery(data: dict[str, Any]) -> None:
    # Never log measurement values or untrusted sender text.
    def counter(value: object) -> int | None:
        return value if type(value) is int and 0 <= value < 2**63 else None

    def timestamp(value: object) -> str | None:
        if not isinstance(value, str) or len(value) > 48:
            return None
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                return None
            return parsed.astimezone(UTC).isoformat()
        except (ValueError, OverflowError):
            return None

    diagnostics = data.get("_diagnostics")
    entry = diagnostics.get("heart_rate") if isinstance(diagnostics, dict) else None
    info = entry if isinstance(entry, dict) else {}
    permission = info.get("permission_granted")
    samples = data.get("heart_rate")
    logging.getLogger("uvicorn.error").info(
        "activity_sync sequence=%s heart_rate_present=%s samples=%s "
        "diagnostics=%s permission=%s raw=%s filtered=%s read_error=%s "
        "raw_max_time=%s raw_latest_modified_time=%s last_sync=%s",
        counter(data.get("sequence")),
        "heart_rate" in data,
        len(samples) if isinstance(samples, list) else None,
        isinstance(entry, dict),
        permission if isinstance(permission, bool) else None,
        counter(info.get("raw_record_count")),
        counter(info.get("filtered_record_count")),
        bool(info.get("error")) if info else None,
        timestamp(info.get("raw_max_time")),
        timestamp(info.get("raw_latest_modified_time")),
        timestamp(info.get("last_sync")),
    )


def parse_sync(body: bytes, zone: ZoneInfo, generation: int) -> SyncBatch | None:
    data = json.loads(body)
    if not isinstance(data, dict) or data.get("source") != "health_connect":
        raise ValueError("Unsupported source")
    if data.get("test") is True:
        return None
    _log_heart_delivery(data)
    if not {"sequence", "timestamp"} <= data.keys() and not (
        data.keys() & (_RAW_METRICS.keys() | {"daily_totals", "deleted_records"})
    ):
        return None

    payload = _Payload.model_validate(data)
    if payload.timezone is not None:
        try:
            zone = ZoneInfo(payload.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Invalid snapshot time zone") from exc
    timestamp = payload.timestamp.astimezone(UTC)
    if not EPOCH <= timestamp <= datetime.now(UTC) + timedelta(minutes=10):
        raise ValueError("Invalid snapshot time")

    revision = (timestamp - EPOCH) // timedelta(microseconds=1)
    version = {"source_updated": revision, "sequence": payload.sequence, "generation": generation}
    sender_day = timestamp.astimezone(zone).date()
    records = []
    seen = set()
    for total in payload.daily_totals:
        if not EPOCH.date() <= total.day <= sender_day or total.day in seen:
            raise ValueError("Invalid snapshot day")
        seen.add(total.day)
        day = total.day.isoformat()
        start = datetime.combine(total.day, time.min, tzinfo=zone).astimezone(UTC)
        details = version | {"partial": total.day == sender_day}
        for metric, value in total.metrics().items():
            if value is not None:
                records.append(
                    ActivityRecord(metric, "health_connect", day, start, None, value, day, details)
                )

    def add(
        metric: str,
        item: _RawRecord,
        start: datetime,
        end: datetime | None,
        value: float | None,
        *,
        allow_open_interval: bool = False,
        **details: object,
    ) -> None:
        limit = timestamp + timedelta(minutes=10)
        last_eligible_time = start if allow_open_interval else end or start
        if not EPOCH <= start <= (end or start) or last_eligible_time > limit:
            raise ValueError("Invalid Health Connect measurement interval")
        partial = allow_open_interval and end is not None and end > timestamp
        if item.source:
            details["origin"] = item.source
        records.append(
            ActivityRecord(
                metric,
                "health_connect",
                item.uuid,
                start,
                end,
                value,
                details=version | details | {"partial": partial},
            )
        )

    for item in payload.heart_rate:
        add("heart_rate", item, item.time, None, item.bpm)
    for item in payload.oxygen_saturation:
        add("spo2", item, item.time, None, item.percentage)
    for item in payload.sleep:
        start, minutes, stages = _sleep_details(item)
        add("sleep", item, start, item.session_end_time, minutes, stages=stages)
    for item in payload.exercise:
        add(
            "workout",
            item,
            item.start_time,
            item.end_time,
            item.duration_seconds / 60,
            label=item.name or item.type,
            title=item.title,
            meters=item.meters,
            kcal=item.kcal,
        )

    for key, (metric, field) in _POINT_METRICS.items():
        for raw in _array(data, key):
            if not isinstance(raw, dict) or not raw.get("uuid") or field not in raw:
                continue
            item = _Point.model_validate(raw)
            value = _MEASUREMENT.validate_python(raw[field])
            details = {}
            if (extra := _RESEARCH_DETAILS.get(key)) is not None and extra in raw:
                details[extra] = _MEASUREMENT.validate_python(raw[extra])
            add(metric, item, item.time, None, value, **details)
    for key, (metric, field) in _INTERVAL_METRICS.items():
        for raw in _array(data, key):
            if not isinstance(raw, dict) or not raw.get("uuid") or field not in raw:
                continue
            item = _Interval.model_validate(raw)
            # A source can update the count for a window that has yet to end.
            add(
                metric, item, item.start_time, item.end_time,
                _MEASUREMENT.validate_python(raw[field]), allow_open_interval=True,
            )

    deleted = [
        (_RAW_METRICS[item.type], item.uuid)
        for item in payload.deleted_records
        if item.type in _RAW_METRICS
    ]
    return SyncBatch(generation, payload.sequence, revision, records, deleted, data)
