import io
import json
import sys
from datetime import UTC, datetime

import pytest

from venom_module_smart_home import activity_usb as usb
from venom_module_smart_home.activity_store import ActivityRecord, open_store, upsert_records


def test_usb_fill_idempotent_cross_source_and_conflicts(tmp_path):
    path = tmp_path / "activity.sqlite3"
    with open_store(path) as db:
        upsert_records(
            db,
            [
                ActivityRecord(
                    "heart_rate",
                    source,
                    str(i),
                    datetime.fromtimestamp(1700000000 + i + 0.125, UTC),
                    None,
                    70,
                )
                for i, source in enumerate(("archive", "health_connect", "mi_fitness"))
            ],
        )
        before = db.execute("SELECT * FROM activity_records ORDER BY rowid").fetchall()
    text = (
        "\ufeff1700000000,350\r\n1700000001,350\n1700000002,450\n"
        "1700000003,480\n1700000003,480\n1700000004,500\n1700000004,505\n"
    )
    assert usb.import_usb(path, text, dry_run=True) == {
        "samples": 5,
        "existing": 2,
        "conflicts": 2,
        "missing": 1,
        "added": 0,
    }
    assert usb.import_usb(path, text)["added"] == 1
    assert usb.import_usb(path, text)["added"] == 0
    with open_store(path) as db:
        rows = db.execute("SELECT * FROM activity_records ORDER BY rowid").fetchall()
        assert rows[:-1] == before
        assert rows[-1][1:3] == ("mi_fitness", "usb-hr:1700000003")
        assert rows[-1][5] == 96


@pytest.mark.parametrize("text", ["", "wrong", "1700000000,499", "9999999999,450", "1700000000,0"])
def test_bad_input_rejected_before_write(tmp_path, text):
    with pytest.raises(ValueError):
        usb.import_usb(tmp_path / "missing", text)
    with pytest.raises(FileNotFoundError):
        usb.import_usb(tmp_path / "missing", "1700000000,350")


def test_usb_cli_uses_module_policy_and_checks_profile(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["usb", "--dry-run"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("1700000000,400\n"))
    calls = []
    monkeypatch.setattr(usb, "ensure_module_mutation_allowed", lambda **kw: calls.append(kw))
    path = tmp_path / "wrong.sqlite3"
    monkeypatch.setattr(usb, "resolve_module_state_path", lambda **kw: path)
    with pytest.raises(ValueError, match="profile"):
        usb.main()
    path = tmp_path / "data/modules/dev/smart_home/activity.sqlite3"
    with open_store(path):
        pass
    usb.main()
    assert calls[-1]["module_id"] == "smart_home"
    assert json.loads(capsys.readouterr().out)["missing"] == 1


def test_wireless_switch_preserves_original_samples(tmp_path):
    path = tmp_path / "activity.sqlite3"
    with open_store(path):
        pass
    sample = "1700000000,350"
    with pytest.raises(ValueError, match="transport"):
        usb.import_usb(path, sample, transport="other")
    assert usb.import_usb(path, sample, transport="wifi", dry_run=True)["missing"] == 1
    assert usb.import_usb(path, sample, transport="wifi")["added"] == 1
    both = sample + "\n1700000001,400"
    assert usb.import_usb(path, both)["added"] == 1
    assert usb.import_usb(path, both, transport="wifi")["existing"] == 2
    assert usb.import_usb(path, "1700000001,500", transport="wifi")["conflicts"] == 1
    with open_store(path) as db:
        rows = db.execute(
            "SELECT value, json_extract(details, '$.transport') "
            "FROM activity_records ORDER BY start_at"
        )
        assert [tuple(row) for row in rows] == [(70, "wifi"), (80, "usb")]
