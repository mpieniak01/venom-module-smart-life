import json
import os
from datetime import UTC, datetime, timedelta

import pytest

from venom_module_smart_home.activity_pilot import import_inbox, import_pilot, registry
from venom_module_smart_home.activity_store import open_store


def test_comparison(tmp_path):
    p = tmp_path / "activity.sqlite3"
    assert not registry(p)
    with open_store(p) as db:
        db.execute("INSERT INTO activity_health_deletions VALUES('heart_rate','gone',10,1,1)")
    now = datetime.now(UTC)
    item = dict(
        time=(now - timedelta(hours=1)).isoformat(),
        uuid="same#100",
        source="com.xiaomi.wearable",
        bpm=75,
    )
    data = dict(
        timestamp=now.isoformat(),
        source="health_connect",
        sequence=0,
        errors={},
        heart_rate=[item, dict(item, uuid="gone#100")],
        daily_totals=[dict(date=(now.date() - timedelta(days=1)).isoformat(), steps=500)],
    )

    def run(**kwargs):
        return import_pilot(p, json.dumps(data).encode(), **kwargs)

    assert run(dry_run=True)["missing"] == 1
    assert not registry(p)
    assert run()["added"] == 1
    assert run()["matched"] == 1
    assert registry(p)["pilot"]["added"] == 0
    item["uuid"] = "another"
    assert run()["covered"] == 1
    item["bpm"] = 88
    assert run()["conflicts"] == 1
    item["uuid"] = "same#100"
    assert run()["conflicts"] == 1
    with open_store(p) as db:
        assert db.execute("select value from activity_records").fetchall() == [(75,)]
    data["timestamp"] = (now - timedelta(days=1)).isoformat()
    with pytest.raises(ValueError):
        run()


def test_export(tmp_path):
    p = tmp_path / "activity.sqlite3"
    f = tmp_path / "hlth_center_fitness_data.csv"
    assert not import_inbox(p, tmp_path)
    f.write_text('Sid,Key,Time,Value,UpdateTime\n1,heart_rate,1774742400,"{""bpm"":62}",100\n')
    assert not import_inbox(p, tmp_path)
    os.utime(f, (100, 100))
    assert import_inbox(p, tmp_path)["added"] == 1
    assert import_inbox(p, tmp_path) is None
    f.write_text(f.read_text().replace("62", "61"))
    os.utime(f, (100, 100))
    assert import_inbox(p, tmp_path)["conflicts"] == 1
    assert registry(p)["archive"]["added"] == 0


def test_newer_daily_movement_export_replaces_partial_report(tmp_path):
    p = tmp_path / "activity.sqlite3"
    f = tmp_path / "hlth_center_aggregated_fitness_data.csv"
    header = "Sid,Key,Time,Value,UpdateTime,Tag\n"

    def report(steps, revision):
        f.write_text(
            header + f'1,steps,1774742400,"{{""steps"":{steps}}}",{revision},daily_report\n'
        )
        os.utime(f, (100, 100))
        return import_inbox(p, tmp_path)

    assert report(100, 1774750000)["added"] == 1
    assert report(500, 1774830000)["updated"] == 1
    assert report(120, 1774760000)["conflicts"] == 1
    with open_store(p) as db:
        assert db.execute("SELECT value FROM activity_records").fetchall() == [(500,)]
