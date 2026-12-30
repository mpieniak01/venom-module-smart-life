from __future__ import annotations

import json
import os
import sqlite3
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

_UNITS = {
    "steps": "steps",
    "sleep": "min",
    "heart_rate": "bpm",
    "resting_heart_rate": "bpm",
    "spo2": "%",
    "distance": "m",
    "active_calories": "kcal",
    "total_calories": "kcal",
    "stress": "score",
}
_DAY_TOTALS = {"steps", "sleep", "distance", "active_calories", "total_calories"}
_MONTH_TOTALS = _DAY_TOTALS - {"sleep"}
_MOVEMENT_METRICS = {"steps", "distance"}
_SHORT_SAMPLE_METRICS = {f"{metric}_sample": metric for metric in sorted(_MONTH_TOTALS)}
_PERIOD_DAYS = {"today": 1, "7d": 7, "30d": 30, "90d": 90}
_SCHEMA_VERSION = 3
_MAX_SLEEP_SESSIONS = 14
_MAX_WORKOUTS = 50
_MI_FITNESS_PACKAGE = "com.xiaomi.wearable"
_HEALTH_SAMPLE_METRICS = {
    "heart_rate", "skin_temperature_delta", "speed", "power", "steps_cadence",
    "cycling_pedaling_cadence",
}
_Key = TypeVar("_Key", date, datetime)


@dataclass(frozen=True, slots=True)
class ActivityRecord:
    metric: str
    source: str
    external_id: str
    start: datetime
    end: datetime | None
    value: float | None
    day: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


def health_sample_source(package: Any) -> str | None:
    if package == _MI_FITNESS_PACKAGE:
        return "mi_fitness"
    if isinstance(package, str) and (
        package in {"android", "com.android.healthconnect.controller"}
        or package.startswith("com.android.healthconnect.phone.")
    ):
        return "android"
    return None


def activity_timezone_name() -> str:
    return os.getenv("VENOM_SMART_HOME_ACTIVITY_TIMEZONE", "").strip() or "Europe/Warsaw"


def _utc_iso(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError("Activity timestamps must include an offset")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


@contextmanager
def open_store(path: Path) -> Iterator[sqlite3.Connection]:
    """Open a transactional writer and create its private database on first use."""
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)
    with closing(sqlite3.connect(path, timeout=15)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        _initialize(connection)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS activity_last_import ON activity_records(imported_at) "
            "WHERE source != 'health_connect'"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS activity_last_sync ON activity_records(source_updated) "
            "WHERE source = 'health_connect'"
        )
        yield connection
        # Writers are short-lived. Include tables not queried by this connection.
        connection.execute("PRAGMA optimize=0x10002").fetchall()


def _initialize(connection: sqlite3.Connection) -> None:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version == _SCHEMA_VERSION:
        return
    if version == 1:
        _initialize_health_deletions(connection)
        return
    if version == 2:
        connection.execute(
            "ALTER TABLE activity_health_deletions ADD COLUMN generation INTEGER NOT NULL DEFAULT 0"
        )
        connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        return
    if version != 0:
        raise ValueError(f"Unsupported activity database version: {version}")
    connection.execute(
        """
        CREATE TABLE activity_records (
            metric TEXT NOT NULL,
            source TEXT NOT NULL,
            external_id TEXT NOT NULL,
            start_at TEXT NOT NULL,
            end_at TEXT,
            value REAL,
            day TEXT,
            details TEXT NOT NULL,
            source_updated INTEGER,
            imported_at TEXT NOT NULL DEFAULT (STRFTIME('%Y-%m-%dT%H:%M:%f', 'now') || '+00:00'),
            PRIMARY KEY (metric, source, external_id)
        )
        """
    )
    connection.execute(
        "CREATE INDEX activity_records_end ON activity_records(COALESCE(end_at, start_at)) "
        "WHERE day IS NULL"
    )
    connection.execute(
        "CREATE INDEX activity_records_day ON activity_records(day) WHERE day IS NOT NULL"
    )
    _initialize_health_deletions(connection)


def _initialize_health_deletions(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE activity_health_deletions (
            metric TEXT NOT NULL,
            external_id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            sequence INTEGER NOT NULL,
            generation INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (metric, external_id)
        )
        """
    )
    connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")


def record_health_deletions(
    connection: sqlite3.Connection,
    deletions: Iterable[tuple[str, str]],
    generation: int,
    sequence: int,
    revision: int,
) -> int:
    """Remember removals so delayed phone deliveries cannot recreate an older record."""
    saved = 0
    for metric, identifier in deletions:
        cursor = connection.execute(
            """
            INSERT INTO activity_health_deletions
                (metric, external_id, revision, sequence, generation)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(metric, external_id) DO UPDATE SET
                revision = excluded.revision,
                sequence = excluded.sequence,
                generation = excluded.generation
            WHERE (excluded.generation, excluded.sequence) > (generation, sequence)
            """,
            (metric, identifier, revision, sequence, generation),
        )
        saved += cursor.rowcount
        # Sample identifiers can include a timestamp suffix on the original record ID.
        connection.execute(
            """
            DELETE FROM activity_records
            WHERE source = 'health_connect' AND metric = :metric AND day IS NULL
                AND (external_id = :identifier
                     OR (external_id >= :sample_start AND external_id < :sample_end))
                AND CASE WHEN json_extract(details, '$.sequence') IS NULL
                    THEN source_updated < :revision
                    ELSE (COALESCE(json_extract(details, '$.generation'), 0),
                          json_extract(details, '$.sequence')) <= (:generation, :sequence)
                END
            """,
            {
                "metric": metric,
                "identifier": identifier,
                "sample_start": identifier + "#",
                "sample_end": identifier + "$",
                "revision": revision,
                "generation": generation,
                "sequence": sequence,
            },
        )
    return saved


def live_records(
    connection: sqlite3.Connection,
    records: Iterable[ActivityRecord],
    generation: int,
    sequence: int,
) -> Iterator[ActivityRecord]:
    for record in records:
        if record.day is None:
            parent = (
                record.external_id.split("#", 1)[0]
                if record.metric in _HEALTH_SAMPLE_METRICS
                else record.external_id
            )
            deleted = connection.execute(
                """
                SELECT 1 FROM activity_health_deletions
                WHERE metric = ? AND external_id IN (?, ?) AND (generation, sequence) >= (?, ?)
                """,
                (record.metric, record.external_id, parent, generation, sequence),
            ).fetchone()
            if deleted:
                continue
        yield record


def upsert_records(connection: sqlite3.Connection, records: Iterable[ActivityRecord]) -> int:
    """Insert new observations, replace corrections and skip unchanged payloads."""
    cursor = connection.executemany(
        """
        INSERT INTO activity_records (
            metric, source, external_id, start_at, end_at, value, day, details, source_updated
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(metric, source, external_id) DO UPDATE SET
            start_at = excluded.start_at,
            end_at = excluded.end_at,
            value = excluded.value,
            day = excluded.day,
            details = excluded.details,
            source_updated = excluded.source_updated,
            imported_at = excluded.imported_at
        WHERE CASE
            WHEN excluded.source = 'health_connect'
                AND json_extract(excluded.details, '$.sequence') IS NOT NULL
                AND json_extract(activity_records.details, '$.sequence') IS NOT NULL
            THEN (COALESCE(json_extract(excluded.details, '$.generation'), 0),
                  json_extract(excluded.details, '$.sequence'))
                > (COALESCE(json_extract(activity_records.details, '$.generation'), 0),
                   json_extract(activity_records.details, '$.sequence'))
            ELSE source_updated IS NULL OR excluded.source_updated > source_updated OR
                (excluded.source_updated = source_updated AND
                 (json_extract(activity_records.details, '$.sequence') IS NULL OR
                  json_extract(excluded.details, '$.sequence') >
                      json_extract(activity_records.details, '$.sequence')))
        END
            AND (start_at IS NOT excluded.start_at OR end_at IS NOT excluded.end_at
                OR value IS NOT excluded.value OR day IS NOT excluded.day
                OR details IS NOT excluded.details)
        """,
        (_record_tuple(item) for item in records),
    )
    return cursor.rowcount


def _record_tuple(record: ActivityRecord) -> tuple[Any, ...]:
    start = _utc_iso(record.start)
    end = _utc_iso(record.end) if record.end is not None else None
    if end is not None and end < start:
        raise ValueError("Activity record ends before it starts")
    return (
        record.metric,
        record.source,
        record.external_id,
        start,
        end,
        record.value,
        record.day,
        json.dumps(record.details, sort_keys=True, separators=(",", ":"), allow_nan=False),
        record.details.get("source_updated"),
    )


@dataclass(frozen=True, slots=True)
class _Window:
    period: str
    zone: ZoneInfo
    now: datetime
    start: datetime | None

    @property
    def today(self) -> date:
        return self.now.astimezone(self.zone).date()

    @property
    def short(self) -> bool:
        return self.period == "24h"

    @property
    def granularity(self) -> str:
        if self.short:
            return "hour"
        return "month" if self.period == "all" else "day"

    def report_start(self) -> str:
        return self.start.astimezone(self.zone).date().isoformat() if self.start else "0001-01-01"

    def day_start(self, day: date) -> datetime:
        return datetime.combine(day, time.min, tzinfo=self.zone).astimezone(UTC)


def _make_window(period: str, timezone: str, now: datetime | None) -> _Window:
    zone = ZoneInfo(timezone)
    now = datetime.now(UTC) if now is None else datetime.fromisoformat(_utc_iso(now))
    if period == "24h":
        start = now - timedelta(hours=24)
    elif period == "all":
        start = None
    else:
        day = now.astimezone(zone).date() - timedelta(days=_PERIOD_DAYS[period] - 1)
        start = datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC)
    return _Window(period, zone, now, start)


@dataclass(slots=True)
class _Bucket:
    sleep_minutes: list[float] | None = None
    total: float = 0.0
    values: int = 0
    low: float | None = None
    high: float | None = None
    count: int = 0
    coverage_days: int = 0
    partial: bool = False
    daily_report: bool = False
    device_report: bool = False
    daily_revision: tuple[int, str] | None = None

    def add(
        self,
        value: float,
        low: float | None = None,
        high: float | None = None,
        count: int = 1,
        partial: bool = False,
    ) -> None:
        self.total += value
        self.values += 1
        self.count += count
        low = value if low is None else low
        high = value if high is None else high
        self.low = low if self.low is None else min(self.low, low)
        self.high = high if self.high is None else max(self.high, high)
        self.partial |= partial

    def value(self, total: bool) -> float | None:
        if not self.values:
            return None
        return self.total if total else self.total / self.values

    def point(self, timestamp: datetime, day: str | None, total: bool) -> dict[str, Any]:
        return {
            "at": _utc_iso(timestamp),
            "day": day,
            "value": self.value(total),
            "low": self.low,
            "high": self.high,
            "count": self.count,
            "coverage_days": self.coverage_days,
            **({"sleep_minutes": self.sleep_minutes} if self.sleep_minutes else {}),
            "partial": self.partial,
        }


def _row_bucket_key(row: sqlite3.Row, metric: str, window: _Window) -> date | datetime:
    if row["day"]:
        return date.fromisoformat(row["day"])
    timestamp = datetime.fromisoformat(
        (row["end_at"] if metric == "sleep" else None) or row["start_at"]
    )
    if not window.short:
        return timestamp.astimezone(window.zone).date()
    if metric in _DAY_TOTALS:
        hour = timestamp.astimezone(window.zone).replace(minute=0, second=0, microsecond=0)
        return hour.astimezone(UTC)
    return timestamp


def _prefer_sleep_sessions(rows: Iterable[sqlite3.Row]) -> Iterator[sqlite3.Row]:
    preferred = {}
    for row in rows:
        if row["metric"] != "sleep" or row["source"] != "health_connect" or row["day"] is not None:
            yield row
            continue
        if row["value"] is None:
            continue
        details = json.loads(row["details"])
        origin = details.get("origin")
        if not origin:
            yield row
            continue
        key = (origin, row["start_at"])
        # One writer can send a shorter and an extended record for the same sleep.
        # Prefer the completed, longer record without removing either from session details.
        rank = (not details.get("partial", False), row["end_at"] or "", row["source_updated"] or 0)
        previous = preferred.get(key)
        if previous is None or rank > previous[0]:
            preferred[key] = rank, row
    yield from (row for _, row in preferred.values())


def _sleep_minutes(row, cutoff):
    """Count only the prefix preceding a later overlapping session."""
    if cutoff is None or row["end_at"] <= cutoff:
        return row["value"]
    if row["start_at"] >= cutoff:
        return 0
    boundary = datetime.fromisoformat(cutoff)
    stages = json.loads(row["details"]).get("stages")
    if not stages:
        # Without stages only the duration outside the overlap is certain.
        overlap = datetime.fromisoformat(row["end_at"]) - boundary
        return max(0, row["value"] - overlap.total_seconds() / 60)
    seconds = 0.0
    for stage in stages:
        if stage["stage"] in {"light", "deep", "rem", "sleeping"}:
            left = datetime.fromisoformat(stage["start"])
            right = min(boundary, datetime.fromisoformat(stage["end"]))
            seconds += max(0, (right - left).total_seconds())
    return min(row["value"], seconds / 60)


def _daily_sleep(rows, window):
    """Combine live sleep by local wake date without changing stored sessions."""
    days = defaultdict(list)
    for row in _prefer_sleep_sessions(rows):
        if (row["metric"] != "sleep" or row["day"] or not row["end_at"]
                or row["source"] == "archive" or row["value"] is None):
            yield row
            continue
        wake = datetime.fromisoformat(row["end_at"])
        if window.start is None or wake >= window.start:
            days[wake.astimezone(window.zone).date()].append(row)
    for sessions in days.values():
        # Keep a single daily series so a nap from another reader also contributes.
        source = "health_connect" if any(
            r["source"] == "health_connect" for r in sessions
        ) else sessions[0]["source"]
        cutoff = None
        for row in sorted(sessions, key=lambda r: (r["end_at"], r["value"]), reverse=True):
            minutes = _sleep_minutes(row, cutoff)
            counted_end = min(cutoff or row["end_at"], row["end_at"])
            cutoff = min(cutoff or row["start_at"], row["start_at"])
            if minutes:
                yield dict(
                    row, value=minutes, source=source,
                    counted_end=counted_end, original_source=row["source"],
                )


def _archive_report_time(revision: int | None) -> datetime | None:
    if revision is None:
        return None
    # Xiaomi exports use epoch seconds; Health Connect uses microseconds.
    try:
        return datetime.fromtimestamp(revision, UTC)
    except (ValueError, OverflowError, OSError):
        return None


def _device_daily_report(row: sqlite3.Row, window: _Window) -> bool:
    if row["source"] != "archive" or not row["day"]:
        return False
    day = date.fromisoformat(row["day"])
    report = _archive_report_time(row["source_updated"])
    # The midnight label is the event date. A revision from inside a closed
    # day may be an incomplete snapshot (e.g. an overnight export).
    boundary = day if day == window.today else day + timedelta(days=1)
    if json.loads(row["details"]).get("provenance") in {
        "user_confirmed_device_reading", "mi_fitness_home_report"
    }:
        boundary = day
    return report is not None and window.day_start(boundary) <= report <= window.now


def _movement_priority(source: str, daily: bool, device: bool) -> int:
    if device:
        return 5
    if daily:
        return 4 if source == "health_connect" else 3
    return {"health_connect": 2, "mi_fitness": 1, "android": 0}.get(source, -1)


def _preferred_movement(groups: dict) -> dict:
    selected = {}
    for (metric, source), buckets in groups.items():
        if metric not in _MOVEMENT_METRICS:
            continue
        for day, bucket in buckets.items():
            priority = _movement_priority(source, bucket.daily_report, bucket.device_report)
            key = metric, day
            if key not in selected or priority > selected[key][0]:
                selected[key] = priority, source, bucket
    preferred = defaultdict(dict)
    for (metric, day), (_, source, bucket) in selected.items():
        preferred[metric, source][day] = bucket
    return preferred


def _buckets(
    rows: Iterable[sqlite3.Row], window: _Window, contributions: dict
) -> tuple[
    dict[tuple[str, str], dict[date | datetime, _Bucket]],
    dict[str, set[str | None]],
    set[tuple[str, str]],
]:
    groups: dict[tuple[str, str], dict[date | datetime, _Bucket]] = defaultdict(dict)
    phone_groups = set()
    synced_intervals: dict[tuple[str, str], deque[tuple[str, str]]] = defaultdict(deque)
    health_origins: dict[str, set[str | None]] = defaultdict(set)
    from_at = _utc_iso(window.start) if window.start else ""
    step_end: dict[tuple[str, bool], str] = {}
    for row in _daily_sleep(rows, window):
        raw_metric, source, value = row["metric"], row["source"], row["value"]
        is_synced_sample = window.short and raw_metric in _SHORT_SAMPLE_METRICS
        metric = _SHORT_SAMPLE_METRICS.get(raw_metric, raw_metric)
        if value is None or metric not in _UNITS:
            continue
        details = json.loads(row["details"])
        origin = details.get("origin")
        if details.get("transport") in ("usb", "wifi"):
            phone_groups.add((metric, source))
        if is_synced_sample:
            source = health_sample_source(origin) or source
        if row["day"] is None:
            start, end = row["start_at"], row["end_at"]
            if metric == "sleep" and (end or start) < from_at:
                continue
            if start < from_at and metric != "sleep":
                # A total for an interval cannot be divided accurately at the window boundary.
                continue
            step_key = (source, is_synced_sample)
            if metric == "steps" and end is not None and start < step_end.get(step_key, ""):
                continue
            group = (metric, source)
            if is_synced_sample:
                synced_intervals[group].append((start, end or start))
            elif synced := synced_intervals.get(group):
                # Sync rows come first. Imports are sorted by start, so expired
                # intervals can be discarded as we walk each series.
                while synced and synced[0][1] <= start and synced[0][0] != start:
                    synced.popleft()
                if synced and (synced[0][0] == start or synced[0][0] < (end or start)):
                    continue
            if metric == "steps" and end is not None:
                step_end[step_key] = end
        if metric == "sleep" and "counted_end" in row.keys():
            contributions[row["original_source"], row["external_id"]] = {
                "end": row["counted_end"], "minutes": value,
            }
        key = _row_bucket_key(row, metric, window)
        if source == "health_connect":
            health_origins[metric].add(origin)
        partial = details.get("partial", row["day"] is None)
        bucket = groups[metric, source].setdefault(key, _Bucket())
        if not window.short and metric in _MOVEMENT_METRICS:
            if row["day"]:
                # A daily total supersedes intervals for the same source/day.
                revision = (row["source_updated"] or 0, row["external_id"])
                if bucket.daily_revision is not None and revision <= bucket.daily_revision:
                    continue
                bucket = groups[metric, source][key] = _Bucket(
                    daily_report=True, daily_revision=revision,
                    device_report=_device_daily_report(row, window),
                )
                if source == "archive" and not bucket.device_report and row["source_updated"]:
                    partial = True
            elif bucket.daily_report:
                continue
        bucket.add(value, details.get("low"), details.get("high"), details.get("count", 1), partial)
        if not window.short:
            bucket.coverage_days = 1
            if metric == "sleep" and row["day"] is None and window.period != "all":
                if bucket.sleep_minutes is None:
                    bucket.sleep_minutes = []
                bucket.sleep_minutes.append(value)
    if not window.short:
        _mark_partial_days(groups, window.today)
    return groups, health_origins, set(synced_intervals) | phone_groups


def _mark_partial_days(groups: dict, today: date) -> None:
    by_metric: dict[str, set[date]] = defaultdict(set)
    for (metric, source), buckets in groups.items():
        if source != "archive":
            by_metric[metric].update(buckets)
    for (metric, source), buckets in groups.items():
        for day, point in buckets.items():
            if day == today or (
                source == "archive" and not point.device_report and day in by_metric[metric]
            ):
                point.partial = True


def _month_rollup(metric: str, days: dict[date, _Bucket]) -> dict[date, _Bucket]:
    months: dict[date, _Bucket] = {}
    for day, point in days.items():
        month = day.replace(day=1)
        merged = months.setdefault(month, _Bucket())
        value = point.value(metric in _DAY_TOTALS)
        if value is not None:
            merged.add(value, point.low, point.high, point.count, point.partial)
            merged.coverage_days += 1
    return months


def _following_month(day: date) -> date:
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def _filled_keys(keys: Iterable[_Key], advance: Callable[[_Key], _Key]) -> Iterator[_Key]:
    first, last = min(keys), max(keys)
    while first < last:
        yield first
        first = advance(first)
    yield last


def _short_keys(buckets: Iterable[datetime], hourly: bool) -> Iterator[datetime]:
    previous = None
    gap = timedelta(hours=1)
    for timestamp in sorted(buckets):
        if previous is not None and timestamp - previous > gap:
            yield previous + gap
            if hourly:
                missing = previous + gap * 2
                while missing < timestamp:
                    yield missing
                    missing += gap
        yield timestamp
        previous = timestamp


def _series_points(
    metric: str, buckets: dict[date | datetime, _Bucket], window: _Window
) -> list[dict[str, Any]]:
    empty = _Bucket()
    if window.short:
        hourly = metric in _DAY_TOTALS
        return [
            buckets.get(key, empty).point(key, None, hourly) for key in _short_keys(buckets, hourly)
        ]
    total = metric in _DAY_TOTALS
    if window.period == "all":
        buckets = _month_rollup(metric, buckets)
        keys = _filled_keys(buckets, _following_month)
        total = metric in _MONTH_TOTALS
    else:
        keys = _filled_keys(buckets, lambda day: day + timedelta(days=1))
    return [
        buckets.get(day, empty).point(window.day_start(day), day.isoformat(), total) for day in keys
    ]


def _read_buckets(connection: sqlite3.Connection, window: _Window) -> Iterable[sqlite3.Row]:
    # Rank synced sleep variants before applying the reporting window.
    end = _utc_iso(window.now)
    start = _utc_iso(window.start) if window.start else ""
    metrics = tuple(_UNITS)
    placeholders = ",".join("?" for _ in metrics)
    # Keep the time range indexable. Older synced sleep variants still take
    # part in deduplication, but never duplicate the inclusive lower bound.
    # Unary + keeps SQLite on the metric/source key for this sparse subset.
    older_sleep = """
        SELECT * FROM activity_records
        WHERE metric = 'sleep' AND source = 'health_connect' AND day IS NULL
            AND +COALESCE(end_at, start_at) < ?
    """
    if window.short:
        sample_metrics = tuple(_SHORT_SAMPLE_METRICS)
        samples = ",".join("?" for _ in sample_metrics)
        return connection.execute(
            f"""
            SELECT * FROM (
                SELECT * FROM activity_records
                WHERE day IS NULL AND COALESCE(end_at, start_at) BETWEEN ? AND ?
                    AND (metric IN ({placeholders})
                         OR (source = 'health_connect' AND metric IN ({samples})))
                UNION ALL
                {older_sleep}
            )
            ORDER BY (metric IN ({samples})) DESC, start_at, external_id
            """,
            (start, end, *metrics, *sample_metrics, start, *sample_metrics),
        )
    return connection.execute(
        f"""
        SELECT * FROM activity_records
        WHERE metric IN ({placeholders}) AND day BETWEEN ? AND ?
        UNION ALL
        SELECT * FROM activity_records
        WHERE metric IN ({placeholders}) AND day IS NULL AND source != 'archive'
            AND COALESCE(end_at, start_at) BETWEEN ? AND ?
        UNION ALL
        {older_sleep}
        ORDER BY start_at, external_id
        """,
        (*metrics, window.report_start(), window.today.isoformat(), *metrics, start, end, start),
    )


def _read_today_totals(
    connection: sqlite3.Connection, window: _Window
) -> dict[str, dict[str, Any]]:
    metrics = tuple(_SHORT_SAMPLE_METRICS.values())
    placeholders = ",".join("?" for _ in metrics)
    rows = connection.execute(
        f"""
        SELECT metric, value, source_updated FROM activity_records
        WHERE source = 'health_connect' AND day = ? AND metric IN ({placeholders})
            AND value IS NOT NULL
        """,
        (window.today.isoformat(), *metrics),
    )
    return {
        metric: {
            "value": value,
            "unit": _UNITS[metric],
            "at": _revision_time(revision) if revision is not None else None,
        }
        for metric, value, revision in rows
    }


def _preferred_daily_movement(
    connection: sqlite3.Connection, window: _Window, start: date, end: date
):
    rows = connection.execute(
        """
        SELECT * FROM activity_records
        WHERE metric IN ('steps', 'distance') AND day BETWEEN ? AND ?
            AND source IN ('archive', 'health_connect') AND value IS NOT NULL
        ORDER BY source_updated, external_id
        """,
        (start.isoformat(), end.isoformat()),
    )
    selected = {}
    for row in rows:
        key = row["metric"], row["day"]
        priority = _movement_priority(row["source"], True, _device_daily_report(row, window))
        if key not in selected or priority >= selected[key][0]:
            selected[key] = priority, row
    return [row for _, row in selected.values()]


def _movement_today_totals(connection: sqlite3.Connection, window: _Window) -> dict:
    totals = {}
    for row in _preferred_daily_movement(connection, window, window.today, window.today):
        if row["source"] != "archive":
            continue
        stamp = _archive_report_time(row["source_updated"])
        totals[row["metric"]] = {
            "value": row["value"], "unit": _UNITS[row["metric"]],
            "source": "archive", "at": _utc_iso(stamp) if stamp else None,
        }
    return totals


def _movement_hourly_series(connection, groups, window, health_origins, synced_samples):
    """Use a reconciled Mi Fitness hourly breakdown where the app exposes it."""
    preferred = {key: buckets for key, buckets in groups.items() if key[0] in _MOVEMENT_METRICS}
    replaced = False
    for row in _preferred_daily_movement(connection, window, window.today, window.today):
        details = json.loads(row["details"])
        hours = details.get("hourly")
        if hours is None or row["source"] != "archive":
            continue
        metric = row["metric"]
        buckets = {}
        for stamp, value in hours:
            bucket = _Bucket()
            bucket.add(value, partial=details.get("partial", True))
            buckets[datetime.fromisoformat(stamp)] = bucket
        for key in list(preferred):
            if key[0] != metric:
                continue
            previous = {
                stamp: bucket for stamp, bucket in preferred[key].items()
                if stamp.astimezone(window.zone).date() != window.today
            }
            if previous:
                preferred[key] = previous
            else:
                del preferred[key]
        if buckets:
            preferred.setdefault((metric, "archive"), {}).update(buckets)
        replaced = True
    if replaced:
        return _render_series(preferred, window, health_origins, synced_samples)
    return None


def _revision_time(revision: int) -> str:
    return _utc_iso(datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=revision))


def _read_details(
    connection: sqlite3.Connection, metric: str, window: _Window, limit: int
) -> Iterable[sqlite3.Row]:
    return connection.execute(
        """
        SELECT * FROM activity_records
        WHERE metric = ? AND day IS NULL AND COALESCE(end_at, start_at) >= ?
            AND COALESCE(end_at, start_at) <= ?
        ORDER BY COALESCE(end_at, start_at) DESC, source, external_id LIMIT ?
        """,
        (metric, _utc_iso(window.start) if window.start else "", _utc_iso(window.now), limit),
    )


def _reported_writer(source: str, origins: set[str | None]) -> dict[str, str]:
    if source == "health_connect" and origins == {_MI_FITNESS_PACKAGE}:
        return {"writer": "mi_fitness"}
    return {}


def _sleep_session(item: sqlite3.Row) -> dict[str, Any]:
    details = json.loads(item["details"])
    record_key = json.dumps((item["source"], item["external_id"]))
    return {
        "id": sha256(record_key.encode("utf-8")).hexdigest(),
        "start": item["start_at"],
        "end": item["end_at"],
        "source": item["source"],
        "value": item["value"],
        "stages": details.get("stages", []),
        "score": details.get("score"),
        **_reported_writer(item["source"], {details.get("origin")}),
    }


def _workout(item: sqlite3.Row) -> dict[str, Any]:
    details = json.loads(item["details"])
    return {
        "start": item["start_at"],
        "end": item["end_at"],
        "source": item["source"],
        "label": details.get("label", ""),
        "minutes": item["value"],
        **_reported_writer(item["source"], {details.get("origin")}),
        **{
            field: details[field]
            for field in ("title", "meters", "kcal")
            if details.get(field) is not None
        },
    }


def _database_connection(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=15)
    connection.row_factory = sqlite3.Row
    return connection


def activity_etag(path: Path, period: str, timezone: str, now: datetime) -> str | None:
    """Track committed writes and records crossing either edge of the report."""
    if not path.is_file():
        return None
    window = _make_window(period, timezone, now)
    stat = path.stat()
    # WAL commits can leave the main file untouched.
    if path.with_name(path.name + "-wal").exists():
        return None
    key = [period, timezone, window.today, int(now.timestamp()) // 900,
           stat.st_ino, stat.st_size, stat.st_mtime_ns,
           stat.st_ctime_ns]
    with closing(_database_connection(path)) as connection:
        connection.execute("BEGIN")
        if connection.execute("PRAGMA user_version").fetchone()[0] not in (1, 2, _SCHEMA_VERSION):
            return None
        key.append(connection.execute(
            "SELECT MAX(COALESCE(end_at, start_at)) FROM activity_records "
            "WHERE day IS NULL AND COALESCE(end_at, start_at) <= ?",
            (_utc_iso(now),),
        ).fetchone()[0])
        if window.short and window.start:
            # Intervals expire by start, sleep and detail rows by end.
            start = _utc_iso(window.start)
            key.extend(connection.execute(
                "SELECT MIN(COALESCE(end_at, start_at)), "
                "MIN(CASE WHEN start_at >= ? THEN start_at END) FROM activity_records "
                "WHERE day IS NULL AND COALESCE(end_at, start_at) >= ?",
                (start, start),
            ).fetchone())
    return 'W/"' + sha256(repr(key).encode()).hexdigest() + '"'


SYNC_WINDOW_FIELDS = {"backfill", "window_start", "window_end", "window_complete"}


def _render_series(groups, window, health_origins, synced_samples):
    series = []
    for (metric, source), buckets in sorted(groups.items()):
        points = _series_points(metric, buckets, window)
        latest_point = next(point for point in reversed(points) if point["value"] is not None)
        series.append(
            {
                "metric": metric,
                "source": source,
                **({"synced": True} if (metric, source) in synced_samples else {}),
                **_reported_writer(source, health_origins.get(metric, set())),
                "unit": _UNITS[metric],
                "points": points,
                **({
                    "daily_values": {
                        day.isoformat(): bucket.value(False)
                        for day, bucket in buckets.items()
                    },
                } if metric == "heart_rate" and window.period == "all" else {}),
                "latest": {key: latest_point[key] for key in ("at", "value", "partial")},
            }
        )
    return series


def activity_data(
    path: Path, period: str, timezone: str, now: datetime | None = None
) -> dict[str, Any]:
    window = _make_window(period, timezone, now)
    data = {
        "period": period,
        "timezone": timezone,
        "granularity": window.granularity,
        "last_measurement_at": None,
        "last_imported_at": None,
        "last_synced_at": None,
        "series": [],
        "sleep_sessions": [],
        "workouts": [],
    }
    if window.short:
        data["today_totals"] = {}
    if not path.is_file():
        return data
    with closing(_database_connection(path)) as connection:
        connection.execute("BEGIN")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            return data
        if version not in (1, 2, _SCHEMA_VERSION):
            raise ValueError(f"Unsupported activity database version: {version}")
        if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='activity_sync_reports'"
        ).fetchone():
            data["sync_reports"] = [
                json.loads(row[0]) for row in connection.execute(
                    "SELECT summary FROM activity_sync_reports ORDER BY id DESC LIMIT 32"
                )
            ]
            from .activity_diagnostics import public_key

            # Older reports counted backfill envelope fields as skipped samples.
            for report in data["sync_reports"]:
                report["rows"] = [
                    row for row in report["rows"] if row["key"] not in SYNC_WINDOW_FIELDS
                ]
                for row in report["rows"]:
                    key = row["key"]
                    daily = key.startswith("daily_totals.")
                    row["key"] = public_key(key.removeprefix("daily_totals."), daily)
                    row["fields"] = sorted({
                        "?" if f.startswith("?") and f not in {"?[]", "?{}"} else f
                        for f in row.get("fields", [])
                    })
        from .activity_insights import insights

        if summary := insights(connection, window.now, window.zone):
            today = _read_today_totals(connection, window) | _movement_today_totals(
                connection, window
            )
            summary["steps"] = today.get("steps", {}).get("value")
            data["insights"] = summary
        measured_metrics = (*_UNITS, *_SHORT_SAMPLE_METRICS, "workout")
        placeholders = ",".join("?" for _ in measured_metrics)
        sample_placeholders = ",".join("?" for _ in _SHORT_SAMPLE_METRICS)
        latest = connection.execute(
            f"""
            SELECT MAX(COALESCE(end_at, start_at))
            FROM activity_records INDEXED BY activity_records_end
            WHERE metric IN ({placeholders}) AND day IS NULL AND COALESCE(end_at, start_at) <= ?
                AND (metric NOT IN ({sample_placeholders})
                     OR json_extract(details, '$.partial') = 0)
            """,
            (*measured_metrics, _utc_iso(window.now), *_SHORT_SAMPLE_METRICS),
        ).fetchone()[0]
        contributions = {}
        groups, health_origins, synced_samples = _buckets(
            _read_buckets(connection, window), window, contributions
        )
        if window.short:
            data["today_totals"] = _read_today_totals(connection, window)
            data["movement_today_totals"] = _movement_today_totals(connection, window)
            sleep = [
                bucket.total
                for (metric, source), buckets in groups.items()
                if metric == "sleep" and source != "archive"
                for hour, bucket in buckets.items()
                if hour.astimezone(window.zone).date() == window.today
            ]
            if sleep:
                data["today_totals"]["sleep"] = {"value": sum(sleep), "unit": "min", "at": None}
        if period != "today" and not groups.get(("heart_rate", "health_connect")):
            last_heart = connection.execute(
                """
                SELECT MAX(start_at) FROM activity_records
                WHERE metric = 'heart_rate' AND source = 'health_connect'
                    AND day IS NULL AND value IS NOT NULL AND start_at <= ?
                """,
                (_utc_iso(window.now),),
            ).fetchone()[0]
            if last_heart:
                measured_day = datetime.fromisoformat(last_heart).astimezone(window.zone).date()
                age = (window.today - measured_day).days
                data["previous_heart_rate"] = {
                    "at": last_heart,
                    "period": next(
                        (key for key in ("7d", "30d", "90d") if age < _PERIOD_DAYS[key]), "all"
                    ),
                }
        data["last_measurement_at"] = latest
        data["last_imported_at"] = connection.execute(
            "SELECT MAX(imported_at) FROM activity_records WHERE source != 'health_connect'"
        ).fetchone()[0]
        last_sync = connection.execute(
            "SELECT MAX(source_updated) FROM activity_records WHERE source = 'health_connect'"
        ).fetchone()[0]
        if version >= 2:
            last_deletion = connection.execute(
                "SELECT MAX(revision) FROM activity_health_deletions"
            ).fetchone()[0]
            if last_deletion is not None:
                last_sync = max(last_sync or last_deletion, last_deletion)
        if last_sync is not None:
            data["last_synced_at"] = _revision_time(last_sync)
        data["series"] = _render_series(groups, window, health_origins, synced_samples)
        if window.short:
            hourly = _movement_hourly_series(
                connection, groups, window, health_origins, synced_samples
            )
            if hourly is not None:
                data["movement_series"] = hourly
        else:
            data["movement_series"] = _render_series(
                _preferred_movement(groups), window, health_origins, synced_samples
            )
        data["sleep_sessions"] = [
            {
                **_sleep_session(item),
                "counted": contributions.get((item["source"], item["external_id"])),
            }
            for item in _read_details(
                connection, "sleep", window, _MAX_SLEEP_SESSIONS if period == "all" else -1
            )
        ]
        data["workouts"] = [
            _workout(item) for item in _read_details(connection, "workout", window, _MAX_WORKOUTS)
        ]
    return data
