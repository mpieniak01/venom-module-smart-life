"""Private device events and recent, non-clinical activity summaries."""

import json
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from statistics import mean
from zoneinfo import ZoneInfo

from .activity_store import open_store

_EVENT = re.compile(
    r'time="([0-9 :-]{19})" type=(SCREEN_INTERACTIVE|SCREEN_NON_INTERACTIVE|'
    r"KEYGUARD_HIDDEN|KEYGUARD_SHOWN)"
)


def import_screen(path, text, *, dry_run=False, now=None):
    now = now or datetime.now(UTC)
    lines = text.lstrip("\ufeff").strip().splitlines()
    zone = ZoneInfo(lines[0].strip())
    events = set()
    for line in lines[1:]:
        match = _EVENT.fullmatch(line.strip())
        if not match:
            continue
        stamp = datetime.fromisoformat(match[1]).replace(tzinfo=zone).astimezone(UTC)
        if now - timedelta(hours=26) <= stamp <= now + timedelta(minutes=2):
            events.add((int(stamp.timestamp()), match[2]))
    if not events:
        raise ValueError("No screen events")
    added = 0
    if not dry_run:
        with open_store(path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS screen_events (stamp INTEGER, kind TEXT, "
                "PRIMARY KEY(stamp, kind)) WITHOUT ROWID"
            )
            added = db.executemany(
                "INSERT OR IGNORE INTO screen_events VALUES (?,?)", sorted(events)
            ).rowcount
    return {"events": len(events), "added": added}


def _average(values):
    return round(mean(values), 1) if values else None


def _screen(db, start, end, sleep):
    events = db.execute(
        "SELECT stamp,kind FROM screen_events WHERE stamp BETWEEN ? AND ? ORDER BY stamp,kind",
        (int(start.timestamp()), int(end.timestamp())),
    )
    wakes = 0
    opened = unlocked = None
    durations, sessions, unlocks = [], [], []
    for stamp, kind in events:
        if kind == "SCREEN_INTERACTIVE":
            wakes += 1
            opened = stamp
        elif kind == "KEYGUARD_HIDDEN":
            unlocks.append(stamp)
            unlocked = stamp
        else:
            if kind == "SCREEN_NON_INTERACTIVE" and opened is not None:
                durations.append(stamp - opened)
                opened = None
            if unlocked is not None:
                sessions.append(stamp - unlocked)
                unlocked = None
    result = {
        "minutes": round(sum(durations) / 60) if durations else None,
        "unlocks": len(unlocks) if durations or unlocks else None,
        "wakes": wakes if wakes or unlocks else None,
        "unlocked": round(sum(sessions) / 60) if sessions else None,
        "session": _average(sessions),
        "first": None,
        "last": None,
        "night": None,
    }
    if sleep and unlocks:
        a, b = (s.timestamp() for s in sleep)
        if a >= start.timestamp():
            result["night"] = sum(a <= t < b for t in unlocks)
        result["first"] = next((t for t in unlocks if t >= b), None)
        result["last"] = next((t for t in reversed(unlocks) if t < a), None)
    return result


def _habits(db, today):
    days = [[], []]
    for day, value in db.execute(
        "SELECT day, MAX(value) FROM activity_records INDEXED BY activity_records_day "
        "WHERE day IS NOT NULL AND day >= ? AND day < ? AND source='health_connect' "
        "AND metric='steps' AND value IS NOT NULL GROUP BY day",
        ((today - timedelta(days=28)).isoformat(), today.isoformat()),
    ):
        days[datetime.fromisoformat(day).weekday() >= 5].append(value)
    return {
        "weekday": _average(days[0]),
        "weekend": _average(days[1]),
        "average": _average(days[0] + days[1]),
        "days": sum(map(len, days)),
    }


def _gaps(intervals, sleep):
    gaps = []
    previous = None
    for a, b in sorted(intervals):
        if previous and a > previous and not (sleep and previous < sleep[1] and a > sleep[0]):
            gaps.append((a - previous).total_seconds() / 60)
        previous = max(previous or b, b)
    return {
        "longest": round(max(gaps)) if gaps else None,
        "breaks": sum(g >= 60 for g in gaps) if gaps else None,
        "intervals": len(intervals),
        "typical": round(_average(gaps)) if gaps else None,
    }


def insights(db, now, zone):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='screen_events'").fetchone():
        return None
    start = now - timedelta(hours=24)
    samples = defaultdict(dict)
    nights, intervals = {}, []
    rows = db.execute(
        "SELECT metric,start_at,end_at,value,source,details FROM activity_records "
        "INDEXED BY activity_records_end "
        "WHERE day IS NULL AND COALESCE(end_at,start_at) BETWEEN ? AND ? AND value IS NOT NULL "
        "AND ((source='health_connect' AND metric IN ('sleep','heart_rate','spo2','steps_sample')) "
        "OR (source='mi_fitness' AND metric='stress')) ORDER BY COALESCE(end_at,start_at)",
        (
            (now - timedelta(days=7)).isoformat(timespec="microseconds"),
            now.isoformat(timespec="microseconds"),
        ),
    )
    for metric, first, last, value, source, details in rows:
        a = datetime.fromisoformat(first)
        b = datetime.fromisoformat(last) if last else a
        if metric == "sleep" and b > a:
            key = b.astimezone(zone).date()
            if key not in nights or value > nights[key][2]:
                nights[key] = (a, b, value, json.loads(details).get("stages", []))
        elif a >= start:
            if metric == "steps_sample" and value > 0:
                intervals.append((a, b))
            else:
                samples[metric][a] = value
    sleep = None
    recovery = {}
    if nights and (night := nights[max(nights)])[1] >= start:
        a, b, minutes, stages = night
        sleep = (a, b)
        recovery = {"start": a.timestamp(), "end": b.timestamp(), "minutes": minutes}
        for stage in stages:
            name = stage.get("stage")
            if name in ("deep", "light", "rem") and stage.get("end") and stage.get("start"):
                duration = datetime.fromisoformat(stage["end"]) - datetime.fromisoformat(
                    stage["start"]
                )
                recovery[name] = recovery.get(name, 0) + round(duration.total_seconds() / 60)
        for key in ("heart_rate", "spo2"):
            recovery[key] = _average([v for t, v in samples[key].items() if a <= t < b])

    def spread(index):
        if len(nights) < 2:
            return None
        # Circular range, so 23:50 and 00:10 are twenty minutes apart.
        times = [v[index].astimezone(zone) for v in nights.values()]
        minutes = sorted(t.hour * 60 + t.minute for t in times)
        following = minutes[1:] + [minutes[0] + 1440]
        return 1440 - max(b - a for a, b in zip(minutes, following, strict=True))

    return {
        "screen": _screen(db, start, now, sleep),
        "recovery": recovery,
        "gaps": _gaps(intervals, sleep),
        "habits": _habits(db, now.astimezone(zone).date()),
        "wakeSpread": spread(1),
        "bedSpread": spread(0),
        "nights": len(nights),
        "load": {key: _average(list(samples[key].values())) for key in ("stress", "heart_rate")},
        "lastEvent": db.execute("SELECT MAX(stamp) FROM screen_events").fetchone()[0],
    }
