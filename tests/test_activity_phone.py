import json
from datetime import UTC, datetime, timedelta

import pytest

from venom_module_smart_home.activity_phone import METRICS, import_movement_reports, import_phone
from venom_module_smart_home.activity_store import (
    ActivityRecord,
    activity_data,
    open_store,
    upsert_records,
)

SAMPLE = """HrItem(sid=1, time=1700000000, hr=350)
RestHrItem(time=1700000000, restHr=300)
Spo2Item(time=1700000000, sid=1, spo2=99)
StepItem(sid=1, time=1700000000, steps=20, distance=15, calories=3)
CaloriesItem(time=1700000000, calories = 2.4, sid=1)
StressItem(sid=1, time=1700000000, stress=15)
TrainingLoadItem(time=1700000000, wtlSum=3)
SleepStateItem(startTime=1700000000, endTime=1700000600, sleepState=3)
SleepStateItem(startTime=1700000600, endTime=1700000900, sleepState=5)
TemperatureItem(time=1700000000, bodyTemp=37.0, skinTemp=33.2)
ValidStandItem(startTime=1700000000, endTime=1700003600, sid=1)
WeightItem(time=1700000000, sid=1, weight=73.0, bmi=22.3)"""


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "activity.sqlite3"
    with open_store(p):
        pass
    return p


def test_all_metrics_idempotent(path):
    assert import_phone(path, SAMPLE, dry_run=True)["missing"] == len(METRICS)
    assert import_phone(path, SAMPLE)["added"] == len(METRICS)
    assert import_phone(path, SAMPLE, transport="usb")["existing"] == len(METRICS)
    with open_store(path) as db:
        rows = {
            m: (v, json.loads(d))
            for m, v, d in db.execute("select metric,value,details from activity_records")
        }
        assert rows["weight"][1]["bmi"] == 22.3
        assert rows["heart_rate"][0] == 70
        assert rows["sleep"][0] == 10
        assert len(rows["sleep"][1]["stages"]) == 2
        assert rows["active_calories"][0] == 2.4
        assert "sid" not in json.dumps(rows)
        assert db.execute("select count(*) from activity_phone_checks").fetchone()[0] >= 1


def test_intervals_and_conflicts(path):
    t = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=2)
    with open_store(path) as db:
        from venom_module_smart_home.activity_store import upsert_records

        upsert_records(
            db,
            [
                ActivityRecord(
                    "steps_sample",
                    "health_connect",
                    "1",
                    t - timedelta(seconds=5),
                    t + timedelta(minutes=5),
                    30,
                    details={"origin": "com.xiaomi.wearable"},
                ),
                ActivityRecord("weight", "archive", "w", t - timedelta(hours=1), None, 73),
                ActivityRecord("heart_rate", "archive", "a", t, None, 60),
            ],
        )
    raw = SAMPLE.splitlines()
    text = "\n".join(raw[i] for i in (0, 3, 11)).replace("1700000000", str(int(t.timestamp())))
    out = import_phone(path, text)
    assert out["covered"] == 2 and out["conflicts"] == 1
    assert out["metrics"]["steps"]["overlap"] == 1
    assert import_phone(path, text)["added"] == 0


def test_bad_input_and_partial_sync(path):
    raw = SAMPLE.splitlines()[0]
    for text in ("", "unexpected", raw + "\n" + raw.replace("sid=1", "sid=2")):
        with pytest.raises(ValueError):
            import_phone(path, text)
    assert import_phone(path, raw + "\n" + raw.replace("350", "360"))["conflicts"] == 1
    assert import_phone(path, raw.replace("350", "351"))["invalid"] == 1
    assert import_phone(path, raw.replace("1700000000", "9999999999"))["invalid"] == 1
    assert import_phone(path, SAMPLE.replace("skinTemp=33.2", "skinTemp=null"))["added"] == 12
    assert (
        import_phone(path, SAMPLE.splitlines()[3].replace("sid=1", "sid=hlth.gen_2"))["added"] == 2
    )


HOME_REPORT = (
    "2026-12-29 19:47:17.814|3.60.0i|I|fitness_4488_7502|[HomeDataRepository] STEP - ("
    "DailyStepReport(time=1798498800, time = 2026-12-29 00:00:00, tag='home', "
    "steps=3748, distance=1504, stepRecords=["
    "StepRecord{time = 2026-12-29 07:00:00, steps = 56, distance = 17, calories = 4}, "
    "StepRecord{time = 2026-12-29 15:00:00, steps = 3692, distance = 1487, calories = 278}]"
)


def test_merged_home_report_revisions_and_hourly_chart(path, monkeypatch):
    monkeypatch.setenv("VENOM_SMART_HOME_ACTIVITY_TIMEZONE", "Europe/Warsaw")
    now = datetime.fromisoformat("2026-12-29T20:00:00+01:00")
    earlier = HOME_REPORT.replace("19:47:17.814", "15:31:04.349").replace("steps=3748", "steps=92")
    with open_store(path) as db:
        start = datetime.fromisoformat("2026-12-29T00:00:00+01:00")
        upsert_records(db, [
            ActivityRecord("steps", "health_connect", "daily", start, None, 11975, "2026-12-29"),
            ActivityRecord(
                "steps_sample", "health_connect", "bad", start + timedelta(hours=7),
                start + timedelta(hours=8), 8917, details={"origin": "com.xiaomi.wearable"},
            ),
            ActivityRecord(
                "steps_sample", "health_connect", "previous-evening", start - timedelta(hours=3),
                start - timedelta(hours=2), 120, details={"origin": "com.xiaomi.wearable"},
            ),
        ])
    assert import_movement_reports(path, HOME_REPORT + "\n" + earlier, now=now) == 2
    assert import_movement_reports(path, earlier, now=now) == 0
    assert import_movement_reports(path, HOME_REPORT, now=now) == 0
    result = activity_data(path, "24h", "Europe/Warsaw", now)
    assert result["today_totals"]["steps"]["value"] == 11975
    assert result["movement_today_totals"]["steps"]["value"] == 3748
    assert result["movement_today_totals"]["distance"]["value"] == 1504
    steps = next(s for s in result["movement_series"] if s["metric"] == "steps")
    assert steps["source"] == "archive"
    assert [p["value"] for p in steps["points"] if p["value"] is not None] == [56, 3692]
    previous = next(
        s for s in result["movement_series"] if s["metric"] == "steps" and s["source"] != "archive"
    )
    assert [p["value"] for p in previous["points"] if p["value"] is not None] == [120]
    result = activity_data(path, "7d", "Europe/Warsaw", now + timedelta(days=1))
    steps = next(s for s in result["movement_series"] if s["metric"] == "steps")
    assert steps["points"][0]["value"] == 3748 and steps["points"][0]["partial"]


def test_home_report_invalid_date_conflict_and_unreconciled_hours(path, monkeypatch):
    monkeypatch.setenv("VENOM_SMART_HOME_ACTIVITY_TIMEZONE", "Europe/Warsaw")
    now = datetime.fromisoformat("2026-12-29T20:00:00+01:00")
    for invalid in (HOME_REPORT.replace("1798498800", "1798412400"),
                    HOME_REPORT + "\n" + HOME_REPORT.replace("steps=3748", "steps=999")):
        with pytest.raises(ValueError):
            import_movement_reports(path, invalid, now=now)
    mismatched = HOME_REPORT.replace("steps = 56", "steps = 55")
    assert import_movement_reports(path, mismatched, now=now) == 2
    with open_store(path) as db:
        rows = db.execute("SELECT details FROM activity_records")
        assert all("hourly" not in json.loads(d) for (d,) in rows)
