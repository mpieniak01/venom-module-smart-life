"""Read the supported Mi Fitness log records. Never retain device IDs or log text."""

import json
import math
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .activity_import import _sleep_stages
from .activity_store import (
    ActivityRecord,
    activity_timezone_name,
    health_sample_source,
    open_store,
    upsert_records,
)

# Step calories are metadata, not another active energy total.
FIELDS = {
    "Hr": [("heart_rate", "hr", 1500)],
    "RestHr": [("resting_heart_rate", "restHr", 1500)],
    "Spo2": [("spo2", "spo2", 100)],
    "Stress": [("stress", "stress", 100)],
    "Step": [("steps", "steps", 100000), ("distance", "distance", 100000)],
    "Calories": [("active_calories", "calories", 100000)],
    "TrainingLoad": [("training_load_sum", "wtlSum", 100000)],
    "Temperature": [("body_temperature", "bodyTemp", 60), ("skin_temperature", "skinTemp", 60)],
    "Weight": [("weight", "weight", 1000)],
    "ValidStand": [("standing_interval", "endTime", 0)],
    "SleepState": [("sleep", "sleepState", 5)],
}
METRICS = tuple(metric for fields in FIELDS.values() for metric, _, _ in fields)
MOVEMENT = {"steps", "distance", "active_calories"}
WEIGHT_FIELDS = {
    "bmi",
    "bodyFatRate",
    "moistureRate",
    "boneSaltMass",
    "boneSaltRate",
    "basalMetabolism",
    "proteinRate",
    "proteinMass",
    "fatMass",
    "muscleMass",
}


def _time(value, now):
    if not re.fullmatch(r"[0-9]{10}", value):
        raise ValueError
    stamp = datetime.fromtimestamp(int(value), UTC)
    if stamp > now:
        raise ValueError
    return stamp


def _number(value, limit):
    result = float(value)
    if not 0 <= result <= limit:
        raise ValueError
    return result


def _value(metric, field, limit, data, start, now):
    extra = {}
    if metric == "standing_interval":
        end = _time(data[field], now)
        if not start < end <= start + timedelta(hours=1):
            raise ValueError
        return 1, end, extra
    value = _number(data[field], limit)
    if metric in {"heart_rate", "resting_heart_rate"}:
        if not value or value % 5:
            raise ValueError
        value /= 5
    if metric in {"spo2", "weight"} and not value:
        raise ValueError
    if metric == "steps":
        if not value.is_integer():
            raise ValueError
        extra["step_calories"] = _number(data["calories"], 100000)
    if metric == "weight":
        extra = {
            k: _number(data[k], 100000) for k in WEIGHT_FIELDS if data.get(k) not in (None, "null")
        }
    return value, None, extra


def _sessions(stages):
    groups = []
    for left, right, state in sorted(set(stages)):
        if groups and left < groups[-1][-1][1]:
            raise ValueError("Overlapping sleep stages")
        if not groups or left != groups[-1][-1][1]:
            groups.append([])
        groups[-1].append((left, right, state))
    for group in groups:
        start, end = group[0][0], group[-1][1]
        items = [
            dict(start_time=int(a.timestamp()), end_time=int(b.timestamp()), state=s)
            for a, b, s in group
        ]
        phases, minutes = _sleep_stages({"items": items}, start, end, archive=True)
        if minutes:
            yield ("sleep", "mi_fitness", start, minutes, end, {"stages": phases})


def parse(text, now, errors):
    if not text.strip() or len(text) > 2_000_000:
        raise ValueError("Invalid Mi Fitness payload")
    stages, records, devices = [], [], set()
    for line in text.removeprefix("\ufeff").splitlines():
        match = re.fullmatch(r"([a-zA-Z0-9]+)Item\(([^()]{1,1024})\)", line)
        if not match or match[1] not in FIELDS:
            raise ValueError("Unexpected record")
        kind = match[1]
        try:
            pairs = [part.strip().split("=", 1) for part in match[2].split(",")]
            data = {k.strip(): v.strip() for k, v in pairs}
            if len(data) != len(pairs):
                raise ValueError
            source = "mi_fitness"
            sid = data.get("sid")
            if (
                kind in {"Step", "Calories", "Hr", "Spo2", "Stress", "ValidStand", "Weight"}
                and not sid
            ):
                raise ValueError
            if sid and sid.isdigit():
                devices.add(sid)
            elif sid and sid.startswith("hlth.gen_") and kind in ("Step", "Calories"):
                source = "android"
            elif sid and not (kind == "Weight" and sid == "xiaomiwear_app_manually"):
                raise ValueError
            start = _time(data.get("time") or data["startTime"], now)
            if kind == "SleepState":
                end = _time(data["endTime"], now)
                state = int(data["sleepState"])
                if end <= start or state not in (2, 3, 4, 5):
                    raise ValueError
                stages.append((start, end, state))
                continue
        except (ValueError, KeyError):
            for metric, _, _ in FIELDS[kind]:
                errors[metric] += 1
            continue
        for metric, field, limit in FIELDS[kind]:
            if kind == "Temperature" and data.get(field) == "null":
                continue
            try:
                value, end, extra = _value(metric, field, limit, data, start, now)
                records.append((metric, source, start, value, end, extra))
            except (ValueError, KeyError):
                errors[metric] += 1
    if len(devices) > 1:
        raise ValueError("Multiple wearable sources")
    try:
        records.extend(list(_sessions(stages)))
    except ValueError:
        errors["sleep"] += 1
    return records


def _match(db, metric, source, start, end, zone, refs, incoming):
    # Limit lookups to indexed time ranges, including containing HC intervals.
    if metric == "resting_heart_rate":
        day = start.astimezone(zone).date().isoformat()
        values = db.execute(
            "SELECT value FROM activity_records WHERE day=? AND metric=?", (day, metric)
        ).fetchall()
        if values:
            return [x[0] for x in values], False
    if metric == "weight":
        # A manual entry from summer time can differ by one hour in the export.
        shifted = [(start + timedelta(hours=h)).isoformat(timespec="microseconds") for h in (-1, 1)]
        if db.execute(
            """SELECT 1 FROM activity_records WHERE metric='weight' AND source='archive'
               AND day IS NULL AND COALESCE(end_at, start_at) IN (?,?) AND ABS(value-?)<0.0001""",
            (*shifted, incoming),
        ).fetchone():
            return [], True
    aliases = [metric]
    if metric in MOVEMENT or metric == "stress":
        aliases.append(metric + "_sample")
    if metric == "body_temperature":
        aliases.append("skin_temperature")  # Legacy Xiaomi single_temperature export.
    seconds = 60 if metric in MOVEMENT else 1
    until = end or start + timedelta(seconds=seconds)
    upper = until + timedelta(microseconds=1) if end else until
    if metric == "sleep":
        upper += timedelta(days=1)
    if metric in MOVEMENT:
        upper += timedelta(hours=1)
    rows = db.execute(
        """SELECT metric, source, start_at, end_at, value, details, external_id
           FROM activity_records INDEXED BY activity_records_end
           WHERE day IS NULL AND COALESCE(end_at, start_at)>=?
             AND COALESCE(end_at, start_at)<? AND start_at<? AND metric IN (?,?)""",
        (
            start.isoformat(timespec="microseconds"),
            upper.isoformat(timespec="microseconds"),
            until.isoformat(timespec="microseconds"),
            aliases[0],
            aliases[-1],
        ),
    )
    values, covered = [], False
    for name, origin, left, right, value, details, key in rows:
        writer = health_sample_source(json.loads(details).get("origin")) or origin
        if metric in MOVEMENT and (writer == "android") != (source == "android"):
            continue
        if name != metric and metric == "body_temperature" and origin != "archive":
            continue
        if (
            right
            and datetime.fromisoformat(right) <= start
            and datetime.fromisoformat(left) < start
        ):
            continue
        if origin == "health_connect":
            refs[metric].add((name, key))
        if (
            metric in MOVEMENT | {"sleep"}
            and right
            and (datetime.fromisoformat(left) != start or datetime.fromisoformat(right) != end)
        ):
            covered = True
        else:
            values.append(value)
    return values, covered


def _comparison(db, report, refs, now):
    cutoff = now - timedelta(hours=72)
    rows = db.execute(
        """SELECT metric, external_id FROM activity_records INDEXED BY activity_records_end
           WHERE day IS NULL AND COALESCE(end_at, start_at)>=? AND source='health_connect'""",
        (cutoff.isoformat(timespec="microseconds"),),
    )
    for name, key in rows:
        metric = name.removesuffix("_sample")
        if metric in report:
            report[metric]["reference"] += 1
            if (name, key) in refs[metric]:
                report[metric]["overlap"] += 1


_HOME_REPORT = re.compile(
    r"(?P<observed>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})"
    r"\|3\.60\.0i\|I\|fitness_\d+_\d+\|\[HomeDataRepository\] STEP - \("
    r"DailyStepReport\(time=(?P<epoch>\d{10}), time = (?P<day>\d{4}-\d{2}-\d{2}) 00:00:00, "
    r"tag='home', steps=(?P<steps>\d{1,6}), distance=(?P<distance>\d{1,6})"
    r"(?:, stepRecords=\[(?P<hours>[^]]*)\])?"
)


_HOME_HOUR = re.compile(
    r"StepRecord\{time = (?P<time>\d{4}-\d{2}-\d{2} \d{2}:00:00), "
    r"steps = (?P<steps>\d{1,6}), distance = (?P<distance>\d{1,6}), calories = \d+\}"
)


def _report_hours(text, start, observed, values):
    if text is None:
        return None
    matches = list(_HOME_HOUR.finditer(text))
    if ", ".join(m[0] for m in matches) != text:
        return None
    hours = {}
    for match in matches:
        stamp = datetime.fromisoformat(match["time"]).replace(tzinfo=start.tzinfo)
        if stamp.date() != start.date() or stamp > observed or stamp in hours:
            return None
        hours[stamp] = (int(match["steps"]), int(match["distance"]))
    if tuple(sum(v[i] for v in hours.values()) for i in range(2)) != values:
        return None
    return tuple(
        [[stamp.astimezone(UTC).isoformat(), v[i]] for stamp, v in sorted(hours.items())]
        for i in range(2)
    )


def import_movement_reports(path: Path, text: str, *, now=None):
    """Store the latest Mi Fitness home report per event day, never sum revisions."""
    if not path.is_file() or not text.strip() or len(text) > 1_000_000:
        raise ValueError("Invalid movement reports")
    now = now or datetime.now(UTC)
    zone = ZoneInfo(activity_timezone_name())
    latest = {}
    for line in text.splitlines():
        match = _HOME_REPORT.fullmatch(line)
        if not match:
            raise ValueError("Unexpected movement report")
        observed = datetime.fromisoformat(match["observed"]).replace(tzinfo=zone)
        start = datetime.fromisoformat(match["day"]).replace(tzinfo=zone)
        if int(start.timestamp()) != int(match["epoch"]) or not start <= observed <= now:
            raise ValueError("Invalid movement report date")
        values = (int(match["steps"]), int(match["distance"]))
        if max(values) > 100_000:
            raise ValueError("Invalid movement report value")
        hours = _report_hours(match["hours"], start, observed, values)
        previous = latest.get(start)
        if previous is None or observed > previous[0]:
            latest[start] = observed, values, hours
        elif observed == previous[0] and values != previous[1]:
            raise ValueError("Conflicting movement report")
    records = []
    with open_store(path) as db:
        for start, (observed, values, hours) in latest.items():
            day = start.date().isoformat()
            details = {
                "source_updated": int(observed.timestamp()),
                "sequence": observed.microsecond // 1000,
                "provenance": "mi_fitness_home_report",
                "partial": observed.date() == start.date(),
            }
            for index, (metric, value) in enumerate(
                zip(("steps", "distance"), values, strict=True)
            ):
                key = f"daily:{metric}:{day}"
                metric_details = details | ({"hourly": hours[index]} if hours else {})
                records.append(
                    ActivityRecord(metric, "archive", key, start, None, value, day, metric_details)
                )
        return upsert_records(db, records)


def import_phone(path: Path, text: str, *, dry_run=False, transport="wifi"):
    if not path.is_file() or transport not in ("wifi", "usb"):
        raise ValueError("Invalid phone import target")
    now = datetime.now(UTC)
    zone = ZoneInfo(activity_timezone_name())
    errors = defaultdict(int)
    records = parse(text, now, errors)
    groups = defaultdict(list)
    for metric, source, start, value, end, extra in records:
        groups[metric, source, start].append((value, end, extra))
    report = {
        m: dict(
            samples=0,
            existing=0,
            conflicts=0,
            added=0,
            covered=0,
            invalid=errors[m],
            latest=None,
            reference=0,
            overlap=0,
        )
        for m in METRICS
    }
    store = (
        closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))
        if dry_run
        else open_store(path)
    )
    refs = defaultdict(set)
    pending = []
    with store as db:
        if dry_run:
            db.execute("BEGIN")
        for (metric, source, start), variants in sorted(groups.items()):
            row = report[metric]
            value, end, extra = variants[0]
            row["samples"] += 1
            row["latest"] = max(row["latest"] or "", (end or start).isoformat())
            if any(item != variants[0] for item in variants):
                row["conflicts"] += 1
                continue
            prefix = "usb-hr" if metric == "heart_rate" else "adb-mi"
            key = f"{prefix}:{int(start.timestamp())}"
            values, covered = _match(db, metric, source, start, end, zone, refs, value)
            if values:
                same = all(v is not None and math.isclose(value, v, abs_tol=0.0001) for v in values)
                row["existing" if same else "conflicts"] += 1
            elif covered:
                row["covered"] += 1
            elif db.execute(
                "SELECT 1 FROM activity_records WHERE metric=? AND source=? AND external_id=?",
                (metric, source, key),
            ).fetchone():
                row["conflicts"] += 1
            else:
                details = dict(transport=transport, format="MiFitness-3.60.0i", partial=True)
                pending.append(
                    ActivityRecord(metric, source, key, start, end, value, details=details | extra)
                )
        _comparison(db, report, refs, now)
        if not dry_run:
            if pending and upsert_records(db, pending) != len(pending):
                raise ValueError("Incomplete import")
            for item in pending:
                report[item.metric]["added"] += 1
            db.execute("""CREATE TABLE IF NOT EXISTS activity_phone_checks (
                       slot INTEGER PRIMARY KEY, checked_at TEXT NOT NULL, report TEXT NOT NULL)""")
            db.execute(
                "INSERT OR IGNORE INTO activity_phone_checks VALUES (?,?,?)",
                (int(now.timestamp()) // 900, now.isoformat(), json.dumps(report)),
            )
        totals = {
            k: sum(row[k] for row in report.values())
            for k in ("samples", "existing", "covered", "added", "conflicts", "invalid")
        }
        return dict(**totals, missing=len(pending), metrics=report)
