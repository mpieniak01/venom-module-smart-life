"""On-demand Health Connect and Xiaomi imports. Keep current writers active during comparison."""

import hashlib
import json
import math
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .activity_import import ImportStats, _archive_inputs, _archive_records
from .activity_life_dashboard import parse_sync
from .activity_store import (
    _record_tuple,
    activity_timezone_name,
    health_sample_source,
    live_records,
    open_store,
    upsert_records,
)


def _save(db, name, result, digest=None):
    db.execute("""CREATE TABLE IF NOT EXISTS activity_reader_checks(
        name TEXT NOT NULL, slot INTEGER NOT NULL, at TEXT NOT NULL, report TEXT NOT NULL,
        digest TEXT, PRIMARY KEY(name,slot))""")
    now = datetime.now(UTC)
    db.execute(
        "INSERT OR REPLACE INTO activity_reader_checks VALUES(?,?,?,?,?)",
        (name, int(now.timestamp()) // 900, now.isoformat(), json.dumps(result), digest),
    )


def _known(db, name):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()


def registry(path):
    if not path.is_file():
        return {}
    result = {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if _known(db, "activity_sync_reports"):
            row = db.execute(
                "SELECT summary FROM activity_sync_reports ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row:
                s = json.loads(row[0])
                result["dashboard"] = dict(
                    at=s["at"], samples=sum(r.get("received", 0) or 0 for r in s["rows"])
                )
        if _known(db, "activity_reader_checks"):
            for name in ("pilot", "archive"):
                row = db.execute(
                    "SELECT at,report FROM activity_reader_checks WHERE name=? "
                    "ORDER BY slot DESC LIMIT 1",
                    (name,),
                ).fetchone()
                if row:
                    info = json.loads(row[1])
                    result[name] = dict(
                        at=row[0],
                        **{k: info[k] for k in ("samples", "added", "conflicts", "errors")},
                    )
    return result


def import_pilot(path: Path, body: bytes, *, dry_run=False):
    if not path.is_file() or not 0 < len(body) <= 8_000_000:
        raise ValueError("Invalid snapshot")
    batch = parse_sync(body, ZoneInfo(activity_timezone_name()), 0)
    if (
        not batch
        or batch.deleted
        or batch.sequence != 0
        or not isinstance(batch.data.get("errors"), dict)
    ):
        raise ValueError("Expected read-only snapshot")
    now = datetime.now(UTC)
    if abs(now - datetime.fromisoformat(batch.data["timestamp"])) > timedelta(minutes=10):
        raise ValueError("Expired snapshot")
    totals = Counter(
        samples=len(batch.records), added=0, conflicts=0, errors=len(batch.data["errors"])
    )
    stats = {}
    store = (
        closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))
        if dry_run
        else open_store(path)
    )
    with store as db:
        if dry_run:
            db.execute("BEGIN")
        ids = {(r.metric, r.external_id) for r in batch.records}
        cutoff = (datetime.fromisoformat(batch.data["timestamp"]) - timedelta(hours=72)).astimezone(
            UTC
        )
        previous = db.execute(
            """SELECT metric,external_id FROM activity_records
            INDEXED BY activity_records_end WHERE day IS NULL AND COALESCE(end_at,start_at)>=?
            AND source='health_connect' AND start_at>=?""",
            (cutoff.isoformat(timespec="microseconds"),) * 2,
        )
        for metric, identifier in previous:
            if (metric, identifier) not in ids:
                stats.setdefault(metric, Counter())["absent"] += 1
                totals["absent"] += 1
        for r in live_records(db, batch.records, 0, 0):
            counts = stats.setdefault(r.metric, Counter())
            _, _, _, start, end, *_ = _record_tuple(r)
            old = db.execute(
                """SELECT start_at,end_at,value,details FROM activity_records
                WHERE metric=? AND source='health_connect' AND external_id=?""",
                (r.metric, r.external_id),
            ).fetchone()
            if old:
                details = json.loads(old[3])
                same = old[:2] == (start, end) and (
                    old[2] == r.value
                    or (
                        old[2] is not None
                        and r.value is not None
                        and math.isclose(old[2], r.value, abs_tol=0.0001)
                    )
                )

                def origin(d):
                    return health_sample_source(d.get("origin")) or d.get("origin")

                same = (
                    same
                    and origin(details) == origin(r.details)
                    and details.get("stages") == r.details.get("stages")
                )
                state = (
                    "matched"
                    if same
                    else "provisional"
                    if r.day and r.details.get("partial")
                    else "conflicts"
                )
            elif r.day:
                # The existing daily writer owns mutable totals during comparison.
                state = "daily_pending"
            else:
                duplicate = db.execute(
                    """SELECT value, source, json_extract(details,'$.origin')
                    FROM activity_records INDEXED BY activity_records_end
                   WHERE day IS NULL AND COALESCE(end_at,start_at)=? AND start_at=? AND metric=?
 """,
                    (end or start, start, r.metric),
                ).fetchall()
                package = r.details.get("origin")
                duplicate = [
                    (v,)
                    for v, source, other in duplicate
                    if source != "health_connect"
                    or (health_sample_source(other) or other)
                    == (health_sample_source(package) or package)
                ]
                if duplicate:
                    state = "covered" if all(v == r.value for (v,) in duplicate) else "conflicts"
                elif dry_run:
                    state = "missing"
                else:
                    if upsert_records(db, [r]) != 1:
                        raise ValueError("Unexpected write")
                    state = "added"
            totals[state] += 1
            counts[state] += 1
        report = dict(totals, metrics=stats)
        if not dry_run:
            _save(db, "pilot", report)
        return report


def import_inbox(path, folder):
    """Import an unpacked export; accept newer revisions of daily movement reports."""
    if not folder.is_dir() or not any(folder.glob("*hlth_center*.csv")):
        return
    files = _archive_inputs(folder)
    signature = hashlib.sha256()
    for name, file in sorted(files.items()):
        meta = file.stat()
        if file.is_symlink() or meta.st_mtime > datetime.now().timestamp() - 60:
            return
        signature.update(
            f"{name}:{meta.st_size}:{meta.st_mtime_ns}:{meta.st_ctime_ns}:{meta.st_ino}".encode()
        )
    stamp = signature.hexdigest()
    if path.is_file():
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if (
                _known(db, "activity_reader_checks")
                and db.execute(
                    "SELECT 1 FROM activity_reader_checks WHERE name='archive' "
                    "AND json_extract(report,'$.stamp')=?",
                    (stamp,),
                ).fetchone()
            ):
                return
    fingerprint = hashlib.sha256()
    for name, file in sorted(files.items()):
        if file.is_symlink() or file.stat().st_mtime > datetime.now().timestamp() - 60:
            return
        fingerprint.update(name.encode())
        with file.open("rb") as f:
            fingerprint.update(hashlib.file_digest(f, "sha256").digest())
    digest = fingerprint.hexdigest()
    stats = ImportStats()
    with open_store(path) as db:
        if (
            _known(db, "activity_reader_checks")
            and db.execute(
                "SELECT 1 FROM activity_reader_checks WHERE name='archive' AND digest=?", (digest,)
            ).fetchone()
        ):
            return
        added = conflicts = updated = 0
        for r in _archive_records(folder, stats):
            existing = db.execute(
                "SELECT start_at,end_at,value,day,details FROM activity_records "
                "WHERE metric=? AND source='archive' AND external_id=?",
                (r.metric, r.external_id),
            ).fetchone()
            if existing:
                if existing != _record_tuple(r)[3:8]:
                    revision = r.details.get("source_updated")
                    previous = json.loads(existing[4]).get("source_updated")
                    if (
                        r.metric in {"steps", "distance"} and r.day
                        and revision is not None and (previous is None or revision > previous)
                    ):
                        updated += upsert_records(db, [r])
                    else:
                        conflicts += 1
                continue
            if r.day is None:
                _, _, _, start, end, *_ = _record_tuple(r)
                if db.execute(
                    """SELECT 1 FROM activity_records INDEXED BY activity_records_end
                     WHERE day IS NULL AND COALESCE(end_at,start_at)=? AND start_at=?
                     AND metric=? AND value IS ?""",
                    (end or start, start, r.metric, r.value),
                ).fetchone():
                    continue
            added += upsert_records(db, [r])
        result = dict(
            samples=stats.normalized_records,
            added=added,
            conflicts=conflicts,
            updated=updated,
            errors=stats.invalid_rows,
            skipped=stats.skipped_rows,
            stamp=stamp,
        )
        _save(db, "archive", result, digest)
        return result
