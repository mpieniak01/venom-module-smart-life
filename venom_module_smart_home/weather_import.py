"""Import completed days of outdoor conditions for the Smart Life location."""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from venom_core.core.module_data_policy import ensure_module_mutation_allowed

from venom_module_smart_home.weather_source import collect_weather, weather_client
from venom_module_smart_home.weather_store import WARSAW, save_archive, weather_path

_BATCH_DAYS = 31
_DAY = timedelta(days=1)


def import_history(path: Path, first: date, last: date) -> int:
    """Save each successful batch and return the number of incomplete batches."""
    incomplete = 0
    day = first
    with weather_client(archive=True) as client:
        while day <= last:
            batch_end = min(last, day + timedelta(days=_BATCH_DAYS - 1))
            start = datetime.combine(day, time.min, WARSAW).astimezone(UTC)
            through = datetime.combine(batch_end + _DAY, time.min, WARSAW).astimezone(UTC)
            through -= timedelta(seconds=1)
            rows, errors = collect_weather(start, through, archive=True, client=client)
            changed = save_archive(path, rows, datetime.now(UTC), through) if rows else 0
            if not rows or errors:
                incomplete += 1
            issues = ", ".join(sorted(errors)) or ("no data" if not rows else "ok")
            summary = f"{day} to {batch_end}: {len(rows)} samples, {changed} written ({issues})"
            print(summary, flush=True)
            day = batch_end + _DAY
    return incomplete


def main(argv: list[str] | None = None) -> int:
    yesterday = datetime.now(WARSAW).date() - _DAY
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, default=yesterday)
    parser.add_argument("--path", type=Path, help="Override the local weather database path.")
    args = parser.parse_args(argv)
    if not args.start <= args.end <= yesterday:
        parser.error("Choose an ordered date range ending no later than yesterday.")

    ensure_module_mutation_allowed(module_id="smart_home", operation_name="weather_import")
    incomplete = import_history(args.path or weather_path(), args.start, args.end)
    return int(bool(incomplete))


if __name__ == "__main__":
    raise SystemExit(main())
