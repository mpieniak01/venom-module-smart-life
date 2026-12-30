from asyncio import run
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from sqlite3 import Row
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from venom_module_smart_home.activity_insights import _habits
from venom_module_smart_home.activity_store import (
    ActivityRecord,
    activity_data,
    activity_etag,
    open_store,
    upsert_records,
)
from venom_module_smart_home.activity_summary import summarize_activity
from venom_module_smart_home.api import activity
from venom_module_smart_home.conversation import create_provider


def instant(value: str) -> datetime:
    return datetime.fromisoformat(value + "+00:00")


def record(
    metric: str,
    source: str,
    at: str,
    value: float | None,
    *,
    end: str | None = None,
    day: str | None = None,
    details: dict | None = None,
) -> ActivityRecord:
    return ActivityRecord(
        metric=metric,
        source=source,
        external_id=at,
        start=instant(at),
        end=instant(end) if end else None,
        value=value,
        day=day,
        details=details or {},
    )


def write(path: Path, *records: ActivityRecord) -> int:
    with open_store(path) as connection:
        return upsert_records(connection, records)


def by_series(data: dict, metric: str, source: str) -> dict:
    return next(
        item for item in data["series"] if item["metric"] == metric and item["source"] == source
    )


def test_watch_block_uses_local_day_and_one_reading_per_metric_and_day(tmp_path, monkeypatch):
    path = tmp_path / "activity.sqlite3"
    workout = record("workout", "archive", "2026-12-04T09:00", 30, end="2026-12-04T09:30")
    write(
        path,
        record("steps", "archive", "2026-12-02T00:00", 900, day="2026-12-02"),
        record("steps", "archive", "2026-12-03T00:00", 100, day="2026-12-03"),
        record("steps", "health_connect", "2026-12-03T00:00", 200, day="2026-12-03"),
        record("steps", "health_connect", "2026-12-04T00:00", 500, day="2026-12-04"),
        record("steps", "mi_fitness", "2026-12-04T08:00", 500),
        record("distance", "health_connect", "2026-12-04T00:00", 2200, day="2026-12-04"),
        record("sleep", "health_connect", "2026-12-03T22:20", 400, end="2026-12-04T05:00"),
        record("sleep", "mi_fitness", "2026-12-03T22:20", 400, end="2026-12-04T05:00"),
        record("spo2", "health_connect", "2026-12-04T06:00", 97),
        workout, replace(workout, source="health_connect"),
    )
    now = instant("2026-12-04T12:00")
    weekly = summarize_activity(activity_data(path, "7d", "Europe/Warsaw", now))
    assert "Kroki: 1 600 (suma, dni z danymi: 3)" in weekly
    assert "Treningi w zestawieniu: 1, 30 min" in weekly
    monkeypatch.setenv("VENOM_SMART_HOME_ACTIVITY_ENABLED", "true")
    monkeypatch.setenv("VENOM_SMART_HOME_ACTIVITY_TIMEZONE", "Europe/Warsaw")
    monkeypatch.setattr(activity, "resolve_module_state_path", lambda **_: path)
    monkeypatch.setattr(activity, "activity_data", lambda *args: activity_data(*args, now=now))
    provider = create_provider(None)
    allowed = SimpleNamespace(operator_access=True)
    assert provider.accepts("/dom zegarek dziś", allowed)
    summary = run(provider.handle("/dom zegarek dziś", allowed))
    assert "Aktywność · dzisiaj" in summary
    assert "Kroki: 500" in summary
    assert "Dystans: 2,20 km" in summary
    assert "Sen: 6 godz. 40 min" in summary
    assert "SpO₂: 97,0 %" in summary
    assert "niepełną dobę" in summary
    assert run(provider.handle("dane z zegarka z ostatnich 7 dni", allowed)) == weekly
    denied = run(provider.handle("/dom zegarek", SimpleNamespace(operator_access=False)))
    assert "zaufanego panelu" in denied and "Kroki" not in denied
    monkeypatch.delenv("VENOM_SMART_HOME_ACTIVITY_ENABLED")
    assert "wyłączona" in run(provider.handle("/dom zegarek", allowed))


def test_does_not_create_database_on_read_and_rolls_back(tmp_path):
    path = tmp_path / "activity.sqlite3"
    args = path, "7d", "Europe/Warsaw", instant("2026-12-04T12:00")
    assert activity_data(*args)["series"] == []
    assert not path.exists()

    step = record("steps", "android", "2026-12-04T08:00", 10)
    with pytest.raises(RuntimeError, match="abort"):
        with open_store(path) as connection:
            assert upsert_records(connection, [step]) == 1
            raise RuntimeError("abort")

    assert activity_data(*args)["series"] == []
    assert path.stat().st_mode & 0o777 == 0o600
    assert write(path, step) == 1
    assert write(path, step) == 0
    data = activity_data(*args)
    assert data["last_measurement_at"] == "2026-12-04T08:00:00.000000+00:00"
    assert data["last_imported_at"]
    assert by_series(data, "steps", "android")["latest"]["value"] == 10


def test_keeps_latest_revision_and_allows_corrected_report(tmp_path):
    path = tmp_path / "activity.sqlite3"
    item = record(
        "steps",
        "archive",
        "2026-12-03T00:00",
        100,
        day="2026-12-03",
        details={"source_updated": 20},
    )
    assert write(path, item) == 1
    assert write(path, replace(item, value=80, details={"source_updated": 19})) == 0
    assert write(path, replace(item, value=80, details={})) == 0
    assert write(path, replace(item, value=110)) == 1
    assert write(path, replace(item, value=120, details={"source_updated": 21})) == 1
    data = activity_data(path, "7d", "Europe/Warsaw", instant("2026-12-04T12:00"))
    series = by_series(data, "steps", "archive")
    assert series["latest"]["value"] == 120
    assert series["points"][0]["at"] == "2026-12-02T23:00:00.000000+00:00"


def test_rejects_reversed_or_naive_time_without_partial_write(tmp_path):
    path = tmp_path / "activity.sqlite3"
    item = record("steps", "android", "2026-12-04T08:00", 10)
    for invalid in (
        replace(item, end=instant("2026-12-04T07:59")),
        replace(item, start=datetime(2026, 12, 4, 8)),
    ):
        with pytest.raises(ValueError):
            write(path, item, invalid)
    data = activity_data(path, "7d", "Europe/Warsaw", instant("2026-12-04T12:00"))
    assert data["series"] == []


def test_separates_sources_and_treats_gaps_and_overlap_as_partial(tmp_path):
    path = tmp_path / "activity.sqlite3"
    write(
        path,
        record("steps", "archive", "2026-12-01T00:00", 200, day="2026-12-01"),
        record("steps", "archive", "2026-12-03T00:00", 250, day="2026-12-03"),
        record("steps", "archive", "2026-12-03T10:00", 50),
        record("steps", "mi_fitness", "2026-12-03T10:00", 60, end="2026-12-03T11:00"),
        record("steps", "mi_fitness", "2026-12-03T10:30", 80, end="2026-12-03T11:30"),
        record("steps", "android", "2026-12-03T10:00", 80, end="2026-12-03T11:00"),
        record("steps", "mi_fitness", "2026-12-04T10:00", 100, end="2026-12-04T13:00"),
    )
    data = activity_data(path, "7d", "Europe/Warsaw", instant("2026-12-04T12:00"))
    assert data["granularity"] == "day"
    archive = by_series(data, "steps", "archive")
    assert [point["value"] for point in archive["points"]] == [200, None, 250]
    assert not archive["points"][0]["partial"]
    assert archive["points"][2]["partial"]
    assert by_series(data, "steps", "mi_fitness")["latest"]["value"] == 60
    assert by_series(data, "steps", "android")["latest"]["value"] == 80
    assert data["last_measurement_at"] == "2026-12-03T11:30:00.000000+00:00"


def test_24_hour_range_clips_unsplittable_steps_and_keeps_sleep_across_boundary(tmp_path):
    path = tmp_path / "activity.sqlite3"
    stages = [
        {
            "start": "2026-12-03T08:00:00+00:00",
            "end": "2026-12-03T08:10:00+00:00",
            "stage": "light",
        }
    ]
    write(
        path,
        record("steps", "android", "2026-12-03T07:50", 30, end="2026-12-03T08:50"),
        record("steps", "android", "2026-12-03T09:10", 40, end="2026-12-03T09:40"),
        record("steps", "android", "2026-12-03T11:10", 20, end="2026-12-03T11:40"),
        record("heart_rate", "archive", "2026-12-04T00:03", 62),
        record("heart_rate", "archive", "2026-12-04T05:10", 72),
        record(
            "sleep",
            "mi_fitness",
            "2026-12-03T06:00",
            130,
            end="2026-12-03T08:10",
            details={"stages": stages},
        ),
        record(
            "workout",
            "archive",
            "2026-12-03T11:00",
            25,
            end="2026-12-03T11:25",
            details={"label": "outdoor_walking"},
        ),
    )
    data = activity_data(path, "24h", "Europe/Warsaw", instant("2026-12-04T08:00"))
    assert data["granularity"] == "hour"
    steps = by_series(data, "steps", "android")
    assert [p["value"] for p in steps["points"]] == [40, None, 20]
    assert all(p["day"] is None for p in steps["points"])
    assert [p["value"] for p in by_series(data, "heart_rate", "archive")["points"]] == [
        62,
        None,
        72,
    ]
    assert data["sleep_sessions"][0]["stages"] == stages
    assert data["workouts"][0]["label"] == "outdoor_walking"


def test_sleep_session_ids_survive_overlapping_intervals_and_updates(tmp_path):
    path = tmp_path / "activity.sqlite3"
    now = instant("2026-12-04T12:00")
    first = record("sleep", "health_connect", "2026-12-03T22:00", 420, end="2026-12-04T05:00")
    second = replace(first, external_id="second", value=400)
    archived = replace(first, source="archive", value=390)
    write(path, first, second, archived)

    sessions = activity_data(path, "7d", "Europe/Warsaw", now)["sleep_sessions"]
    ids = {session["value"]: session["id"] for session in sessions}
    assert ids.keys() == {420, 400, 390}
    assert len(set(ids.values())) == 3

    write(path, replace(first, end=instant("2026-12-04T05:15"), value=435))
    sessions = activity_data(path, "7d", "Europe/Warsaw", now)["sleep_sessions"]
    assert {session["value"]: session["id"] for session in sessions} == {
        435: ids[420],
        400: ids[400],
        390: ids[390],
    }


def test_sleep_total_counts_one_complete_session_per_writer_and_start(tmp_path):
    path = tmp_path / "activity.sqlite3"
    now = instant("2026-12-04T20:00")
    details = {"origin": "com.xiaomi.wearable", "partial": False}
    shorter = record(
        "sleep", "health_connect", "2026-12-03T22:00", 200, end="2026-12-04T02:00", details=details
    )
    complete = replace(shorter, external_id="complete", end=instant("2026-12-04T05:30"), value=400)
    partial = replace(
        shorter, external_id="partial", end=instant("2026-12-04T06:00"),
        value=420, details=details | {"partial": True},
    )
    nap = record(
        "sleep", "health_connect", "2026-12-04T11:00", 25, end="2026-12-04T11:30", details=details
    )
    write(path, shorter, complete, partial, nap)

    data = activity_data(path, "7d", "Europe/Warsaw", now)
    assert by_series(data, "sleep", "health_connect")["points"][-1]["value"] == 425
    point = by_series(data, "sleep", "health_connect")["points"][-1]
    assert sorted(point["sleep_minutes"]) == [25, 400]
    assert len(data["sleep_sessions"]) == 4
    assert [s["counted"]["minutes"] for s in data["sleep_sessions"] if s["counted"]] == [25, 400]


@pytest.mark.parametrize("origin", ["com.xiaomi.wearable", None])
def test_sleep_preference_is_consistent_across_local_midnight(tmp_path, origin):
    path = tmp_path / "activity.sqlite3"
    now = instant("2026-12-04T11:00")
    writer = {"origin": origin} if origin else {}
    complete = record(
        "sleep", "health_connect", "2026-12-03T20:00", 160,
        end="2026-12-03T22:50", details=writer | {"partial": False},
    )
    partial = replace(
        complete, external_id="partial", end=instant("2026-12-03T23:10"),
        details=writer | {"partial": True},
    )
    write(path, complete, partial)
    for period in ("today", "7d"):
        data = activity_data(path, period, "Europe/Warsaw", now)
        totals = [
            point["value"]
            for series in data["series"]
            if series["metric"] == "sleep"
            for point in series["points"]
            if point["day"] == "2026-12-04" and point["value"] is not None
        ]
        assert totals == ([] if origin else [160])
    assert len(activity_data(path, "7d", "Europe/Warsaw", now)["sleep_sessions"]) == 2


def test_all_rolls_up_months_and_tracks_covered_days(tmp_path):
    path = tmp_path / "activity.sqlite3"
    write(
        path,
        record("steps", "archive", "2024-10-28T00:00", 40, day="2024-10-28"),
        record("steps", "archive", "2024-10-30T00:00", 20, day="2024-10-30"),
        record("steps", "archive", "2024-12-02T00:00", 50, day="2024-12-02"),
        record(
            "heart_rate",
            "archive",
            "2024-10-28T00:00",
            60,
            day="2024-10-28",
            details={"low": 54, "high": 83, "count": 10},
        ),
        record("heart_rate", "archive", "2024-10-30T00:00", 100, day="2024-10-30"),
        record("sleep", "archive", "2024-10-28T00:00", 240, day="2024-10-28"),
        record("sleep", "archive", "2024-10-30T00:00", 360, day="2024-10-30"),
    )
    data = activity_data(path, "all", "Europe/Warsaw", instant("2026-12-04T12:00"))
    assert data["granularity"] == "month"
    steps = by_series(data, "steps", "archive")["points"]
    assert [item["day"] for item in steps] == ["2024-10-01", "2024-11-01", "2024-12-01"]
    assert [item["value"] for item in steps] == [60, None, 50]
    assert [item["coverage_days"] for item in steps] == [2, 0, 1]
    heart = by_series(data, "heart_rate", "archive")
    assert heart["daily_values"] == {"2024-10-28": 60, "2024-10-30": 100}
    hr_point = heart["points"][0]
    assert (hr_point["value"], hr_point["low"], hr_point["high"], hr_point["count"]) == (
        80,
        54,
        100,
        11,
    )
    assert by_series(data, "sleep", "archive")["latest"]["value"] == 300


def test_uses_local_day_of_waking_and_respects_daylight_saving(tmp_path):
    path = tmp_path / "activity.sqlite3"
    write(
        path,
        record("sleep", "mi_fitness", "2026-03-28T22:30", 360, end="2026-03-29T04:30"),
        record("sleep", "mi_fitness", "2026-03-29T21:30", 350, end="2026-03-30T03:30"),
    )
    data = activity_data(path, "7d", "Europe/Warsaw", instant("2026-03-30T12:00"))
    points = by_series(data, "sleep", "mi_fitness")["points"]
    assert [p["day"] for p in points] == ["2026-03-29", "2026-03-30"]
    assert [p["at"] for p in points] == [
        "2026-03-28T23:00:00.000000+00:00",
        "2026-03-29T22:00:00.000000+00:00",
    ]


def test_missing_heart_rate_points_to_last_synced_day(tmp_path):
    path = tmp_path / "activity.sqlite3"
    now = instant("2026-12-17T05:49:00")
    write(
        path,
        record("heart_rate", "health_connect", "2026-12-10T21:57:00", 72),
        record("heart_rate", "health_connect", "2026-12-18T08:00:00", 68),
        record("heart_rate", "archive", "2026-12-16T08:00:00", 70),
        record("spo2", "health_connect", "2026-12-17T04:58:00", 98),
    )
    for period in ("24h", "7d"):
        data = activity_data(path, period, "Europe/Warsaw", now)
        assert data["previous_heart_rate"] == {
            "at": "2026-12-10T21:57:00.000000+00:00",
            "period": "30d",
        }
        assert not any(
            s["metric"] == "heart_rate" and s["source"] == "health_connect"
            for s in data["series"]
        )
    history = activity_data(path, "30d", "Europe/Warsaw", now)
    assert "previous_heart_rate" not in history
    assert any(s["metric"] == "heart_rate" for s in history["series"])


def test_activity_indexes_and_rolling_window_revision(tmp_path):
    path = tmp_path / "activity.sqlite3"
    write(path, record("steps", "archive", "2026-01-02T10:00:00", 20,
                       end="2026-01-02T10:10:00"),
          record("heart_rate", "health_connect", "2026-01-03T11:00:00", 70))
    with open_store(path) as connection:
        stats = {row[0] for row in connection.execute("SELECT idx FROM sqlite_stat1")}
        assert {"activity_last_import", "activity_last_sync"} <= stats

    def revision(at, period="24h"):
        return activity_etag(path, period, "UTC", instant("2026-01-03T" + at))

    assert revision("09:59:00") == revision("09:59:30")
    assert revision("09:59:30") != revision("10:00:01")
    assert revision("10:00:01") != revision("10:10:01")
    assert revision("10:59:59", "7d") != revision("11:00:00", "7d")


def test_wake_day_sleep_total_with_revision_overlap_and_nap(tmp_path):
    path = tmp_path / "activity.sqlite3"
    now = instant("2026-12-04T16:00")
    night = record("sleep", "health_connect", "2026-12-03T22:00", 180,
                   end="2026-12-04T01:00", details={"origin": "com.xiaomi.wearable"})
    full = replace(night, external_id="full", end=instant("2026-12-04T05:00"), value=419)
    nap = record("sleep", "mi_fitness", "2026-12-04T12:00", 30, end="2026-12-04T12:30")
    duplicate = replace(nap, start=instant("2026-12-04T12:15"), external_id="extended",
                        end=instant("2026-12-04T12:45"))
    yesterday = record("sleep", "health_connect", "2026-12-03T17:00", 30,
                       end="2026-12-03T17:30")
    write(path, yesterday, night)
    assert activity_data(path, "24h", "Europe/Warsaw", now)["today_totals"]["sleep"]["value"] == 180
    write(path, full, nap, duplicate)
    data = activity_data(path, "24h", "Europe/Warsaw", now)
    assert data["today_totals"]["sleep"]["value"] == 464
    assert len(data["sleep_sessions"]) == 5
    weekly = activity_data(path, "7d", "Europe/Warsaw", now)
    assert by_series(weekly, "sleep", "health_connect")["latest"]["value"] == 464


def test_sleep_overlap_excludes_awake_prefix(tmp_path):
    path = tmp_path / "activity.sqlite3"
    stages = [
        {"stage": "light", "start": "2026-12-04T01:00Z", "end": "2026-12-04T01:55Z"},
        {"stage": "awake", "start": "2026-12-04T01:55Z", "end": "2026-12-04T02:05Z"},
        {"stage": "deep", "start": "2026-12-04T02:05Z", "end": "2026-12-04T03:00Z"},
    ]
    first = record("sleep", "health_connect", "2026-12-04T01:00", 110,
                   end="2026-12-04T03:00", details={"stages": stages})
    second = record("sleep", "health_connect", "2026-12-04T02:00", 115,
                    end="2026-12-04T04:00")
    write(path, first, second, replace(second, source="mi_fitness"))
    data = activity_data(path, "24h", "Europe/Warsaw", instant("2026-12-04T10:00"))
    assert data["today_totals"]["sleep"]["value"] == 170


def test_device_daily_movement_supersedes_health_connect_without_adding_samples(tmp_path):
    path = tmp_path / "activity.sqlite3"
    now = instant("2026-12-29T19:00")
    revision = int(instant("2026-12-29T18:55").timestamp())
    write(
        path,
        record("steps", "archive", "2026-12-28T00:00", 5088, day="2026-12-28",
               details={"source_updated": revision}),
        record("steps", "archive", "2026-12-29T00:00", 3748, day="2026-12-29",
               details={"source_updated": revision, "partial": True,
                        "provenance": "user_confirmed_device_reading"}),
        record("steps", "health_connect", "2026-12-28T00:00", 5049, day="2026-12-28"),
        record("steps", "health_connect", "2026-12-29T00:00", 11975, day="2026-12-29"),
        record("steps", "health_connect", "2026-12-29T06:00", 8917,
               end="2026-12-29T06:30"),
        record("steps", "android", "2026-12-29T15:00", 112),
        record("distance", "archive", "2026-12-29T00:00", 1500, day="2026-12-29",
               details={"source_updated": revision}),
        record("distance", "health_connect", "2026-12-29T00:00", 70.3, day="2026-12-29"),
        record("distance", "archive", "2026-12-27T00:00", 10, day="2026-12-27",
               details={"source_updated": int(instant("2026-12-27T00:30").timestamp())}),
        record("distance", "health_connect", "2026-12-27T00:00", 1000, day="2026-12-27"),
    )
    data = activity_data(path, "7d", "Europe/Warsaw", now)
    assert by_series(data, "steps", "health_connect")["latest"]["value"] == 11975
    assert "Kroki: 8 836" in summarize_activity(data)
    assert "Dystans: 2,50 km" in summarize_activity(data)
    monthly = activity_data(path, "all", "Europe/Warsaw", now)
    steps = [s for s in monthly["movement_series"] if s["metric"] == "steps"]
    assert sum(s["latest"]["value"] for s in steps) == 8836
    today = activity_data(path, "24h", "Europe/Warsaw", now)
    assert today["today_totals"]["steps"]["value"] == 11975
    assert today["movement_today_totals"]["steps"]["value"] == 3748
    later = activity_data(path, "7d", "Europe/Warsaw", instant("2026-12-30T12:00"))
    assert "Kroki: 8 836" in summarize_activity(later)
    assert next(s for s in later["movement_series"] if s["metric"] == "steps")["latest"]["partial"]
    with open_store(path) as connection:
        connection.row_factory = Row
        habits = _habits(connection, instant("2026-12-30T12:00"), ZoneInfo("Europe/Warsaw"))
    assert habits["average"] == 5088
    assert habits["days"] == 1
