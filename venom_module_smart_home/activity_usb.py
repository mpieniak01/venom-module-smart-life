"""Receive Mi Fitness 3.60.0i HrItem pairs from the local Windows ADB reader."""

import argparse
import json
import re
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from venom_core.core.module_data_policy import (
    ensure_module_mutation_allowed,
    resolve_module_state_path,
)

from .activity_store import ActivityRecord, open_store, upsert_records


def read_points(text: str) -> dict[int, set[int]]:
    points = defaultdict(set)
    text = text.removeprefix("\ufeff")  # Windows PowerShell to WSL pipe
    if not text.strip() or len(text) > 2_000_000:
        raise ValueError("Invalid ADB payload size")
    now = datetime.now(UTC).timestamp()
    for line in text.splitlines():
        if not re.fullmatch(r"[0-9]{10},[0-9]{1,4}", line):
            raise ValueError("Invalid ADB record")
        second, raw = map(int, line.split(","))
        if second > now or raw % 5 or not 5 <= raw <= 1500:
            raise ValueError("Unexpected time or Mi Fitness scale")
        points[second].add(raw // 5)
    return points


def import_usb(
    path: Path, text: str, *, dry_run: bool = False, transport: str = "usb"
) -> dict[str, int]:
    if transport not in ("usb", "wifi"):
        raise ValueError("Invalid transport")
    points = read_points(text)
    if not path.is_file():
        raise FileNotFoundError("Expected an existing Smart Life database")
    stats = dict(samples=len(points), existing=0, conflicts=0, missing=0, added=0)
    # BEGIN IMMEDIATE serializes the existence check with imports and phone sync.
    store = (
        closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))
        if dry_run
        else open_store(path)
    )
    with store as db:
        if dry_run:
            db.execute("BEGIN")
        pending = []
        for second, values in sorted(points.items()):
            start = datetime.fromtimestamp(second, UTC)
            end = start + timedelta(seconds=1)
            # Keep the original identifier across cable and wireless imports.
            key = f"usb-hr:{second}"
            seen = {
                row[0]
                for row in db.execute(
                    """
                    SELECT value FROM activity_records INDEXED BY activity_records_end
                    WHERE metric='heart_rate' AND day IS NULL
                      AND COALESCE(end_at, start_at) >= ? AND COALESCE(end_at, start_at) < ?
                    UNION ALL
                    SELECT value FROM activity_records
                    WHERE metric='heart_rate' AND source='mi_fitness' AND external_id=?
                    """,
                    (
                        start.isoformat(timespec="microseconds"),
                        end.isoformat(timespec="microseconds"),
                        key,
                    ),
                )
            }
            if len(values) != 1 or (seen and seen != values):
                stats["conflicts"] += 1
            elif seen:
                stats["existing"] += 1
            else:
                pending.append(
                    ActivityRecord(
                        metric="heart_rate",
                        source="mi_fitness",
                        external_id=key,
                        start=start,
                        end=None,
                        value=next(iter(values)),
                        details={"transport": transport, "format": "HrItem-3.60.0i"},
                    )
                )
        stats["missing"] = len(pending)
        if pending and not dry_run:
            stats["added"] = upsert_records(db, pending)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--transport", choices=("usb", "wifi"), default="usb")
    parser.add_argument("--all-metrics", action="store_true")
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--inbox", action="store_true")
    parser.add_argument("--screen", action="store_true")
    args = parser.parse_args()
    ensure_module_mutation_allowed(module_id="smart_home", operation_name="activity_import")
    path = resolve_module_state_path(module_id="smart_home", file_name="activity.sqlite3")
    expected = Path.cwd() / "data/modules/dev/smart_home/activity.sqlite3"
    if path.resolve() != expected.resolve():
        raise ValueError("Unexpected Smart Life profile")
    from .activity_pilot import import_inbox, import_pilot

    if args.screen:
        from .activity_insights import import_screen

        print(json.dumps(import_screen(path, sys.stdin.read(2_000_001), dry_run=args.dry_run)))
        return
    if args.pilot:
        print(
            json.dumps(import_pilot(path, sys.stdin.buffer.read(8_000_001), dry_run=args.dry_run))
        )
        return
    if args.inbox:
        if not args.dry_run:
            print(json.dumps(import_inbox(path, path.parent / "xiaomi-inbox")))
        return
    from .activity_phone import import_phone

    importer = import_phone if args.all_metrics else import_usb
    stats = importer(
        path, sys.stdin.read(2_000_001), dry_run=args.dry_run, transport=args.transport
    )
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
