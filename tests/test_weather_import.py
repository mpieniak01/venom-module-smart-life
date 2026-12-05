from datetime import UTC, date, datetime, timedelta

import pytest

from venom_module_smart_home import weather_import
from venom_module_smart_home.weather_store import weather_data


def test_import_history_writes_batches_and_preserves_partial_success(tmp_path, monkeypatch):
    seen = []

    def collect(start, end, *, archive, client):
        seen.append((start, end, archive))
        sample = {
            "kind": "weather",
            "source": "open_meteo_ifs",
            "time": start.isoformat(),
            "values": {"temperature_2m": 0},
            "units": {"temperature_2m": "°C"},
        }
        return [sample], {"air": "unavailable"} if len(seen) == 1 else {}

    monkeypatch.setattr(weather_import, "collect_weather", collect)
    path = tmp_path / "weather.sqlite3"
    assert weather_import.import_history(path, date(2024, 10, 14), date(2024, 11, 17)) == 1
    assert len(seen) == 2
    assert seen[0][0] == datetime(2024, 10, 13, 22, tzinfo=UTC)
    assert seen[0][1] + timedelta(seconds=1) == seen[1][0]
    assert all(archive for _, _, archive in seen)
    data = weather_data(path, "all", datetime(2024, 11, 18, tzinfo=UTC))
    assert [sample["time"] for sample in data["samples"]] == ["2024-10-14", "2024-11-14"]


def test_empty_batch_leaves_destination_untouched(tmp_path, monkeypatch):
    monkeypatch.setattr(weather_import, "collect_weather", lambda *args, **kwargs: ([], {}))
    path = tmp_path / "weather.sqlite3"
    assert weather_import.import_history(path, date(2024, 10, 14), date(2024, 10, 14)) == 1
    assert not path.exists()


def test_main_checks_range_before_running_and_reports_partial_import(tmp_path, monkeypatch):
    calls = []

    def guard(**kwargs):
        calls.append(kwargs)

    def backfill(path, start, end):
        calls.append((path, start, end))
        return 2

    monkeypatch.setattr(weather_import, "ensure_module_mutation_allowed", guard)
    monkeypatch.setattr(weather_import, "import_history", backfill)
    with pytest.raises(SystemExit) as exc:
        weather_import.main(["--start", "2024-10-14", "--end", "2099-01-01"])
    assert exc.value.code == 2
    assert calls == []

    path = tmp_path / "weather.sqlite3"
    result = weather_import.main(
        ["--start", "2024-10-14", "--end", "2024-10-23", "--path", str(path)]
    )
    assert result == 1
    assert calls == [
        {"module_id": "smart_home", "operation_name": "weather_import"},
        (path, date(2024, 10, 14), date(2024, 10, 23)),
    ]
