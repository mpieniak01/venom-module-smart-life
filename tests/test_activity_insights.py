from datetime import UTC, datetime, timedelta

from venom_module_smart_home.activity_insights import _gaps, import_screen
from venom_module_smart_home.activity_store import activity_data

NOW = datetime(2026, 12, 19, 13, tzinfo=UTC)
EVENTS = """\ufeffEurope/Warsaw
time="2026-12-19 10:00:00" type=SCREEN_INTERACTIVE
time="2026-12-19 10:00:01" type=KEYGUARD_HIDDEN
time="2026-12-19 10:03:00" type=SCREEN_NON_INTERACTIVE
time="2026-12-19 10:04:00" type=KEYGUARD_SHOWN
time="2026-12-19 10:04:00" type=APP package=secret
time="2026-12-19 10:00:01" type=KEYGUARD_HIDDEN
"""


def test_private_replay_and_expiry(tmp_path):
    path = tmp_path / "activity.db"
    import_screen(path, EVENTS, now=NOW, dry_run=True)
    assert not path.exists()
    assert import_screen(path, EVENTS, now=NOW)["added"] == 4
    assert import_screen(path, EVENTS, now=NOW)["added"] == 0
    assert b"secret" not in path.read_bytes()
    report = activity_data(path, "7d", "Europe/Warsaw", NOW)["insights"]
    assert report["screen"]["session"] == 179
    assert report["screen"]["minutes"] == 3
    assert report["screen"]["unlocks"] == 1
    assert report["recovery"] == {}
    assert report["habits"]["average"] is None
    tomorrow = NOW + timedelta(days=1)
    assert activity_data(path, "24h", "UTC", tomorrow)["insights"]["screen"]["unlocks"] is None


def test_overlapping_steps_and_sleep():
    def at(hour):
        return NOW.replace(hour=hour)

    intervals = [(at(0), at(2)), (at(1), at(3)), (at(4), at(5)), (at(11), at(12))]
    result = _gaps(intervals, (at(6), at(10)))
    assert result["longest"] == 60
    assert result["breaks"] == 1
