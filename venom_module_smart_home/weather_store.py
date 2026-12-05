from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import fmean, mode
from typing import Literal

from venom_core.core.module_data_policy import resolve_module_state_path

from .weather_source import BEMOWO_LATITUDE, BEMOWO_LONGITUDE, BEMOWO_TIMEZONE, WARSAW

LOCATION = {
    "name": "Bemowo", "latitude": BEMOWO_LATITUDE, "longitude": BEMOWO_LONGITUDE,
    "timezone": BEMOWO_TIMEZONE,
}
Period = Literal["24h", "7d", "30d", "90d", "all"]
SUM_FIELDS = {"precipitation", "rain", "showers", "snowfall", "sunshine_duration"}
MAX_FIELDS = {"wind_gusts_10m", "uv_index", "uv_index_clear_sky"}
REFRESH_INTERVAL = timedelta(hours=1)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS weather_samples (
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    sample_time TEXT NOT NULL,
    local_day TEXT NOT NULL,
    values_json TEXT NOT NULL,
    units_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (kind, source, sample_time)
);
CREATE INDEX IF NOT EXISTS weather_samples_by_day ON weather_samples (local_day, kind, source);
CREATE TABLE IF NOT EXISTS weather_collection (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    attempted_at TEXT NOT NULL,
    updated_at TEXT,
    status TEXT NOT NULL
);
"""

_UPSERT = """
INSERT INTO weather_samples (kind, source, sample_time, local_day, values_json, units_json,
                             fetched_at)
VALUES (?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (kind, source, sample_time) DO UPDATE SET
    values_json = json_patch(excluded.values_json, weather_samples.values_json),
    units_json = json_patch(excluded.units_json, weather_samples.units_json),
    fetched_at = excluded.fetched_at
WHERE EXISTS (
    SELECT 1 FROM json_each(excluded.values_json) AS incoming
    WHERE json_type(weather_samples.values_json, incoming.fullkey) IS NULL
)
"""


def weather_path() -> Path:
    return resolve_module_state_path(module_id="smart_home", file_name="weather.sqlite3")


def iso_utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def utc_hour(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@contextmanager
def _write(path: Path) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=15)) as conn, conn:
        conn.executescript(_SCHEMA)
        yield conn


def _sample_params(
    row: dict, fetched_at: datetime, through: datetime, since: datetime | None = None
) -> tuple | None:
    when = row["time"]
    if row["kind"] == "astronomy":
        day = date.fromisoformat(when)
        if day > through.astimezone(WARSAW).date() or (
            since is not None and day < since.astimezone(WARSAW).date()
        ):
            return None
    else:
        observed = datetime.fromisoformat(when)
        if observed > through or (since is not None and observed < since):
            return None
        when = utc_hour(observed)
        day = observed.astimezone(WARSAW).date()
    values = {key: value for key, value in row["values"].items() if value is not None}
    if not values:
        return None
    return (
        row["kind"], row["source"], when, day.isoformat(),
        json.dumps(values, allow_nan=False, sort_keys=True),
        json.dumps(row["units"], sort_keys=True), iso_utc(fetched_at),
    )


def save_archive(path: Path, rows: list[dict], fetched_at: datetime, through: datetime) -> int:
    with _write(path) as conn:
        return _save_rows(conn, rows, fetched_at, through)


def _save_rows(
    conn: sqlite3.Connection, rows: list[dict], fetched_at: datetime, through: datetime
) -> int:
    params = (_sample_params(row, fetched_at, through) for row in rows)
    return conn.executemany(_UPSERT, (item for item in params if item is not None)).rowcount


def claim_refresh(path: Path, now: datetime) -> bool:
    with _write(path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO weather_collection (id, attempted_at, status) VALUES (1, ?, 'refreshing')
            ON CONFLICT (id) DO UPDATE SET
                attempted_at = excluded.attempted_at, status = 'refreshing'
            WHERE weather_collection.attempted_at <= ?
            """,
            (iso_utc(now), iso_utc(now - REFRESH_INTERVAL)),
        )
        return cursor.rowcount == 1


def finish_refresh(
    path: Path, started: datetime, finished: datetime, rows: list[dict], errors: dict[str, str]
) -> str:
    with _write(path) as conn:
        # Match the reservation so an interrupted older worker cannot replace its successor's state.
        cursor = conn.execute(
            "UPDATE weather_collection SET status = 'refreshing' WHERE attempted_at = ?",
            (iso_utc(started),),
        )
        if cursor.rowcount == 0:
            return "refreshing"
        since, through = live_window(started)
        params = [_sample_params(row, finished, through, since) for row in rows]
        usable = [item for item in params if item is not None]
        conn.executemany(_UPSERT, usable)
        status = ("partial" if errors else "ready") if usable else "error"
        conn.execute(
            """UPDATE weather_collection SET status = ?, updated_at = coalesce(?, updated_at)
               WHERE attempted_at = ?""",
            (status, iso_utc(finished) if usable else None, iso_utc(started)),
        )
        return status


def _date_floor(now: datetime, period: Period, day: date | None) -> str:
    if day is not None:
        return day.isoformat()
    days = {"24h": 1, "7d": 6, "30d": 29, "90d": 89}
    if period == "all":
        return ""
    return (now.astimezone(WARSAW).date() - timedelta(days=days[period])).isoformat()


def live_window(now: datetime) -> tuple[datetime, datetime]:
    yesterday = now.astimezone(WARSAW).date() - timedelta(days=1)
    start = datetime.combine(yesterday, datetime.min.time(), WARSAW)
    return start.astimezone(UTC), now


def _state(conn: sqlite3.Connection, now: datetime) -> tuple[str | None, str]:
    row = conn.execute("SELECT * FROM weather_collection WHERE id = 1").fetchone()
    if row is None:
        has_data = conn.execute("SELECT 1 FROM weather_samples LIMIT 1").fetchone()
        return None, "ready" if has_data else "empty"
    status = row["status"]
    if status == "refreshing" and row["attempted_at"] <= iso_utc(now - REFRESH_INTERVAL):
        status = "error"
    return row["updated_at"], status


def refresh_status(path: Path, now: datetime) -> str:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return _state(conn, now)[1]


def _decode(row: sqlite3.Row) -> dict:
    return {
        "kind": row["kind"], "source": row["source"], "time": row["sample_time"],
        "values": json.loads(row["values_json"]), "units": json.loads(row["units_json"]),
        "fetched_at": row["fetched_at"],
    }


def _latest(conn: sqlite3.Connection, now: datetime) -> list[dict]:
    latest = []
    for kind in ("weather", "air", "astronomy"):
        limit = now.astimezone(WARSAW).date().isoformat() if kind == "astronomy" else utc_hour(now)
        row = conn.execute(
            """
            SELECT * FROM weather_samples WHERE kind = ? AND sample_time <= ?
            ORDER BY sample_time DESC, (source = 'open_meteo') DESC LIMIT 1
            """,
            (kind, limit),
        ).fetchone()
        if row is not None:
            latest.append(_decode(row))
    return latest


def _stat(field: str, values: list[int | float]) -> float:
    if field in SUM_FIELDS:
        return round(sum(values), 5)
    if field in MAX_FIELDS:
        return max(values)
    if field == "weather_code":
        return mode(reversed(values))
    if field == "wind_direction_10m":
        radians = [math.radians(value) for value in values]
        sine, cosine = sum(map(math.sin, radians)), sum(map(math.cos, radians))
        if math.hypot(sine, cosine) < 1e-8:
            return values[-1]
        return round(math.degrees(math.atan2(sine, cosine)) % 360, 2) % 360
    return round(fmean(values), 5)


def _by_day(rows: Iterator[sqlite3.Row]) -> list[dict]:
    summaries: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    astronomy = []
    for row in rows:
        sample = _decode(row)
        if row["kind"] == "astronomy":
            astronomy.append(sample)
        else:
            summaries[(row["local_day"], row["kind"], row["source"])].append(sample)

    daily = []
    for (day, kind, source), samples in summaries.items():
        fields: dict[str, list[int | float]] = defaultdict(list)
        units = {}
        for sample in samples:
            units.update(sample["units"])
            for name, value in sample["values"].items():
                if isinstance(value, (int, float)):
                    fields[name].append(value)
        daily.append({
            "kind": kind, "source": source, "time": day,
            "values": {name: _stat(name, values) for name, values in fields.items()},
            "units": units, "fetched_at": max(sample["fetched_at"] for sample in samples),
        })
    return sorted(daily + astronomy, key=lambda row: (row["time"], row["kind"], row["source"]))


def weather_data(path: Path, period: Period, now: datetime, day: date | None = None) -> dict:
    granularity = "day" if day is None and period in {"30d", "90d", "all"} else "hour"
    data = {
        "location": LOCATION, "updated_at": None, "status": "empty", "samples": [],
        "latest": [], "granularity": granularity,
    }
    if not path.exists():
        return data

    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        updated_at, status = _state(conn, now)
        after = utc_hour(now - timedelta(hours=24)) if day is None and period == "24h" else ""
        today = now.astimezone(WARSAW).date().isoformat()
        rows = conn.execute(
            """
            SELECT * FROM weather_samples
            WHERE local_day BETWEEN ? AND ?
            AND (kind = 'astronomy' OR sample_time BETWEEN ? AND ?)
            ORDER BY sample_time, kind, source
            """,
            (_date_floor(now, period, day), min(today, day.isoformat()) if day else today,
             after, utc_hour(now)),
        )
        data.update(
            updated_at=updated_at, status=status, latest=_latest(conn, now),
            samples=_by_day(rows) if granularity == "day" else [_decode(row) for row in rows],
        )
    return data
