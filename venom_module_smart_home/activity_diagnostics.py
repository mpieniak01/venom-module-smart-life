"""Bounded summaries of signed deliveries. Never persist raw values or record IDs."""

import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import UTC, datetime

from .activity_life_dashboard import (
    _INTERVAL_METRICS,
    _POINT_METRICS,
    _RAW_METRICS,
    SyncBatch,
    _Exercise,
    _HeartRate,
    _OxygenSaturation,
    _Sleep,
)
from .activity_store import (
    SYNC_WINDOW_FIELDS,
    health_sample_source,
    live_records,
    upsert_records,
)

_FIELDS = {
    "sleep": set(_Sleep.model_fields),
    "exercise": set(_Exercise.model_fields),
    "heart_rate": set(_HeartRate.model_fields),
    "oxygen_saturation": set(_OxygenSaturation.model_fields),
    "deleted_records": {"type", "uuid"},
}
for key, (_, field) in _INTERVAL_METRICS.items():
    _FIELDS[key] = {"uuid", "source", "start_time", "end_time", field}
for key, (_, field) in _POINT_METRICS.items():
    _FIELDS[key] = {"uuid", "source", "time", field}
_FIELDS["blood_pressure"].add("diastolic")
_FIELDS["skin_temperature"].add("baseline_celsius")
_META = {
    *SYNC_WINDOW_FIELDS,
    "timestamp",
    "timezone",
    "app_version",
    "source",
    "sequence",
    "_diagnostics",
    "records_outside_window",
    "test",
    "daily_totals",
}
_DAILY = {"distance_meters": "distance", "elevation_gained_meters": "elevation_gained"}


def _name(key):
    return key if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_.-]{0,63}", key) else "…"


def _fields(items, known):
    fields = set()
    for item in items:
        if isinstance(item, dict):
            for key, value in item.items():
                suffix = (
                    "[]" if isinstance(value, list) else "{}" if isinstance(value, dict) else ""
                )
                label = ("" if key in known else "?") + _name(key) + suffix
                fields.add(label)
                if suffix and key not in known:
                    child = value[0] if isinstance(value, list) and value else value
                    if isinstance(child, dict):
                        for sub in child:
                            fields.add(label + "." + _name(sub))
                            if len(fields) >= 48:
                                break
                if len(fields) >= 48:
                    return sorted(fields) + ["…"]
    return sorted(fields)


def _time(value):
    if isinstance(value, str) and len(value) <= 48:
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo:
                return stamp.astimezone(UTC).isoformat()
        except (ValueError, OverflowError):
            pass
    return None


def _counter(n):
    return n if type(n) is int and 0 <= n < 2**53 else None


def store_delivery(connection: sqlite3.Connection, batch: SyncBatch, deletions_saved: int):
    data = batch.data
    diagnostics = data.get("_diagnostics")
    if not isinstance(diagnostics, dict):
        diagnostics = {}
    outside = data.get("records_outside_window")
    if not isinstance(outside, dict):
        outside = {}
    groups = defaultdict(list)
    for record in batch.records:
        groups[record.metric].append(record)
    counts = {}
    for metric, records in groups.items():
        live = list(live_records(connection, records, batch.generation, batch.sequence))
        counts[metric] = (len(live), upsert_records(connection, live))

    rows = []

    def add(key, metric, items, info, fields, daily=False):
        records = groups.get(metric, [])
        live_count, saved = counts.get(metric, (0, 0))
        recognized = len(records)
        if key == "deleted_records":
            recognized = live_count = len(batch.deleted)
            saved = deletions_saved
        origins = Counter(
            health_sample_source(i.get("source")) or "other"
            for i in items
            if isinstance(i, dict) and i.get("source")
        )
        times = [r.start.astimezone(UTC).isoformat() for r in records]
        if not times:
            times = [
                t
                for i in items
                if isinstance(i, dict)
                if (t := _time(i.get("time") or i.get("start_time") or i.get("timestamp")))
            ]
        window = outside.get(key)
        rows.append(
            dict(
                key=("daily_totals." if daily else "") + _name(key),
                metric=metric,
                received=len(items),
                recognized=recognized,
                saved=saved,
                deleted=recognized - live_count,
                origins=origins,
                fields=fields,
                first=min(times, default=None),
                last=max(times, default=None),
                outside=_counter(window.get("count")) if isinstance(window, dict) else None,
                raw=_counter(info.get("raw_record_count")),
                filtered=_counter(info.get("filtered_record_count")),
                raw_latest=_time(info.get("raw_max_time")),
                error=bool(info.get("error")),
                denied=info.get("permission_granted") is False,
            )
        )

    keys = (data.keys() | diagnostics.keys() | outside.keys()) - _META
    for key in sorted(keys, key=lambda k: (k != "heart_rate", k not in _FIELDS, k))[:80]:
        value = data.get(key, [])
        items = value if isinstance(value, list) else [value]
        info = diagnostics.get(key)
        metric = "deleted_records" if key == "deleted_records" else _RAW_METRICS.get(key)
        add(
            key,
            metric,
            items,
            info if isinstance(info, dict) else {},
            _fields(items, _FIELDS.get(key, set())),
        )
    totals = defaultdict(list)
    for day in data.get("daily_totals", []):
        for key, value in day.items():
            if key != "date" and value is not None:
                totals[key].append(day)
    for key in sorted(totals)[:32]:
        metric = _DAILY.get(key, key)
        add(
            key,
            metric if metric in _INTERVAL_METRICS and key not in _DAILY.values() else None,
            totals[key],
            {},
            [],
            True,
        )
    if not rows:
        return
    report = dict(
        sequence=batch.sequence,
        at=datetime.now(UTC).isoformat(),
        rows=rows,
        truncated=len(keys) > 80 or len(totals) > 32,
    )
    connection.execute("""CREATE TABLE IF NOT EXISTS activity_sync_reports (
        id INTEGER PRIMARY KEY, summary TEXT NOT NULL)""")
    connection.execute(
        "INSERT INTO activity_sync_reports(summary) VALUES (?)",
        (json.dumps(report, separators=(",", ":")),),
    )
    connection.execute("""DELETE FROM activity_sync_reports WHERE id <=
        (SELECT max(id) - 32 FROM activity_sync_reports)""")
