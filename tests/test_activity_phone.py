import json
from datetime import UTC, datetime, timedelta

import pytest

from venom_module_smart_home.activity_phone import METRICS, import_phone
from venom_module_smart_home.activity_store import ActivityRecord, open_store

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
