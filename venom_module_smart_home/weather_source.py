from __future__ import annotations

import math
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, TypedDict
from zoneinfo import ZoneInfo

import httpx

BEMOWO_LATITUDE = 52.24
BEMOWO_LONGITUDE = 20.91
BEMOWO_TIMEZONE = "Europe/Warsaw"
WARSAW = ZoneInfo(BEMOWO_TIMEZONE)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

WEATHER_FIELDS = (
    "temperature_2m",
    "apparent_temperature",
    "dew_point_2m",
    "relative_humidity_2m",
    "surface_pressure",
    "pressure_msl",
    "precipitation",
    "rain",
    "showers",
    "snowfall",
    "snow_depth",
    "wind_speed_10m",
    "wind_direction_10m",
    "wind_gusts_10m",
    "cloud_cover",
    "cloud_cover_low",
    "cloud_cover_mid",
    "cloud_cover_high",
    "visibility",
    "uv_index",
    "uv_index_clear_sky",
    "direct_radiation",
    "diffuse_radiation",
    "shortwave_radiation",
    "sunshine_duration",
    "weather_code",
)
AIR_FIELDS = (
    "pm2_5",
    "pm10",
    "nitrogen_dioxide",
    "ozone",
    "european_aqi",
    "alder_pollen",
    "birch_pollen",
    "grass_pollen",
    "mugwort_pollen",
    "ragweed_pollen",
    "olive_pollen",
)
ASTRONOMY_EVENTS = ("sunrise", "sunset", "moonrise", "moonset")
ASTRONOMY_VALUES = ("daylight_duration", "moon_phase")
ASTRONOMY_FIELDS = ASTRONOMY_EVENTS + ASTRONOMY_VALUES

Kind = Literal["weather", "air", "astronomy"]
Value = float | int | str | None


class WeatherSample(TypedDict):
    kind: Kind
    source: str
    time: str
    values: dict[str, Value]
    units: dict[str, str]


def _fetch(client: httpx.Client, url: str, params: dict[str, str]) -> dict[str, Any]:
    response = client.get(
        url,
        params={
            "latitude": str(BEMOWO_LATITUDE),
            "longitude": str(BEMOWO_LONGITUDE),
            "timezone": "GMT",
            **params,
        },
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("error"):
        raise ValueError("Invalid Open-Meteo response")
    return payload


def _table(
    payload: dict[str, Any], name: str, fields: tuple[str, ...]
) -> tuple[list[Any], dict[str, list[Any]], dict[str, str]]:
    data = payload.get(name)
    units = payload.get(f"{name}_units")
    if not isinstance(data, dict) or not isinstance(units, dict):
        raise ValueError(f"Missing Open-Meteo {name} series")
    times = data.get("time")
    if not isinstance(times, list):
        raise ValueError(f"Missing Open-Meteo {name} timestamps")
    columns = {field: data[field] for field in fields if isinstance(data.get(field), list)}
    column_units = {field: units[field] for field in columns if isinstance(units.get(field), str)}
    return times, columns, column_units


def _numeric(value: object) -> float | int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def _utc_datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Invalid Open-Meteo timestamp")
    parsed = datetime.fromisoformat(value)
    # Open-Meteo omits the UTC offset when returning ISO timestamps with timezone=GMT.
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _utc_string(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def _hourly(
    payload: dict[str, Any],
    interval: tuple[datetime, datetime],
    kind: Kind,
    source: str,
    fields: tuple[str, ...],
) -> list[WeatherSample]:
    times, columns, units = _table(payload, "hourly", fields)
    start, end = interval
    rows: list[WeatherSample] = []
    for index, value in enumerate(times):
        instant = _utc_datetime(value)
        if start <= instant <= end:
            values: dict[str, Value] = {
                field: _numeric(series[index]) if index < len(series) else None
                for field, series in columns.items()
            }
            if any(value is not None for value in values.values()):
                rows.append(
                    {
                        "kind": kind,
                        "source": source,
                        "time": _utc_string(instant),
                        "values": values,
                        "units": units,
                    }
                )
    if not rows:
        raise ValueError("No Open-Meteo hourly values in the requested interval")
    return rows


def _astronomy(payload: dict[str, Any], local_start: date, local_end: date) -> list[WeatherSample]:
    dates, columns, units = _table(payload, "daily", ASTRONOMY_FIELDS)
    by_date: dict[date, dict[str, Value]] = {
        local_start + timedelta(days=index): dict.fromkeys(ASTRONOMY_FIELDS)
        for index in range((local_end - local_start).days + 1)
    }
    for index, raw_date in enumerate(dates):
        utc_day = date.fromisoformat(raw_date)
        for field, series in columns.items():
            value = series[index] if index < len(series) else None
            if field in ASTRONOMY_EVENTS and value is not None:
                moment = _utc_datetime(value)
                local_day = moment.astimezone(WARSAW).date()
                if local_day in by_date:
                    value_utc = _utc_string(moment)
                    existing = by_date[local_day][field]
                    if not isinstance(existing, str) or value_utc < existing:
                        by_date[local_day][field] = value_utc
            elif utc_day in by_date and field in ASTRONOMY_VALUES:
                by_date[utc_day][field] = _numeric(value)
    rows: list[WeatherSample] = [
        {
            "kind": "astronomy",
            "source": "open_meteo",
            "time": day.isoformat(),
            "values": values,
            "units": units,
        }
        for day, values in by_date.items()
        if any(value is not None for value in values.values())
    ]
    if not rows:
        raise ValueError("No Open-Meteo astronomy values in the requested interval")
    return rows


def weather_client(*, archive: bool) -> httpx.Client:
    transport = (
        httpx.HTTPTransport(retries=2, limits=httpx.Limits(keepalive_expiry=30))
        if archive else None
    )
    timeout = httpx.Timeout(12.0, connect=5.0 if archive else 12.0)
    return httpx.Client(timeout=timeout, transport=transport)


def collect_weather(
    start: datetime, end: datetime, *, archive: bool, client: httpx.Client | None = None
) -> tuple[list[WeatherSample], dict[str, str]]:
    """Read an inclusive UTC interval, with astronomy grouped by Warsaw calendar day."""
    if start.utcoffset() is None or end.utcoffset() is None:
        raise ValueError("Expected a time-aware interval in ascending order")
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    if start > end:
        raise ValueError("Expected a time-aware interval in ascending order")
    first_hour = start.replace(minute=0, second=0, microsecond=0)
    if first_hour < start:
        first_hour += timedelta(hours=1)
    last_hour = end.replace(minute=0, second=0, microsecond=0)
    hourly = first_hour <= last_hour
    hour_params = {
        "start_hour": first_hour.strftime("%Y-%m-%dT%H:%M"),
        "end_hour": last_hour.strftime("%Y-%m-%dT%H:%M"),
    }
    local_start, local_end = start.astimezone(WARSAW).date(), end.astimezone(WARSAW).date()
    weather_source = "open_meteo_ifs" if archive else "open_meteo"
    weather_params = {
        "models": "ecmwf_ifs" if archive else "best_match",
        "daily": ",".join(ASTRONOMY_FIELDS),
        # A moonrise in the final hours of a UTC day can be on the next Warsaw date.
        "start_date": (local_start - timedelta(days=1)).isoformat(),
        "end_date": local_end.isoformat(),
    }
    if hourly:
        weather_params.update(hour_params, hourly=",".join(WEATHER_FIELDS))

    samples: list[WeatherSample] = []
    errors: dict[str, str] = {}
    with (nullcontext(client) if client is not None else weather_client(archive=archive)) as client:
        try:
            weather = _fetch(client, ARCHIVE_URL if archive else FORECAST_URL, weather_params)
        except (httpx.HTTPError, ValueError):
            if hourly:
                errors["weather"] = "Open-Meteo weather unavailable"
            errors["astronomy"] = "Open-Meteo astronomy unavailable"
        else:
            if hourly:
                try:
                    samples.extend(
                        _hourly(weather, (start, end), "weather", weather_source, WEATHER_FIELDS)
                    )
                except (TypeError, ValueError):
                    errors["weather"] = "Open-Meteo weather response incomplete"
            try:
                samples.extend(_astronomy(weather, local_start, local_end))
            except (TypeError, ValueError):
                errors["astronomy"] = "Open-Meteo astronomy response incomplete"

        if hourly:
            try:
                air = _fetch(
                    client,
                    AIR_URL,
                    {**hour_params, "domains": "cams_europe", "hourly": ",".join(AIR_FIELDS)},
                )
                samples.extend(_hourly(air, (start, end), "air", "cams_europe", AIR_FIELDS))
            except (httpx.HTTPError, TypeError, ValueError):
                errors["air"] = "Open-Meteo air quality unavailable"
    return samples, errors
