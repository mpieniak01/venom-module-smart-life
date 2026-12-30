import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from venom_module_smart_home import activity_scheduler as sync


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VENOM_SMART_HOME_ACTIVITY_ENABLED", "1")
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu-Venom")
    path = tmp_path / "data/modules/dev/smart_home/activity.sqlite3"
    path.parent.mkdir(parents=True)
    path.touch()
    path.with_name("phone-wifi.enabled").touch()
    monkeypatch.setattr(sync, "resolve_module_state_path", lambda **kw: path)
    monkeypatch.setattr(sync, "ensure_module_mutation_allowed", Mock())
    return path


def test_no_windows_timer_or_linux_callback():
    tools = Path(__file__).resolve().parents[1] / "tools"
    for name in (
        "Install-HeartRate.ps1",
        "Enable-HeartRateWifi.ps1",
        "Sync-HeartRate.ps1",
        "Find-Phone.py",
    ):
        text = (tools / name).read_text().lower()
        assert "wsl.exe" not in text and "\\\\wsl" not in text
        assert "register-scheduledtask" not in text and "start-scheduledtask" not in text
    assert "wsl" not in sync.COMMAND.lower()


def test_not_enabled(database, monkeypatch):
    spawn = AsyncMock()
    monkeypatch.setattr(sync, "collect", spawn)
    monkeypatch.setattr(sync, "ready", AsyncMock(return_value=True))
    monkeypatch.delenv("WSL_DISTRO_NAME")
    asyncio.run(sync.monitor_phone())
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu-Venom")
    assert not sync.enabled(database.parent / "other.sqlite3")
    database.with_name("phone-wifi.enabled").unlink()
    asyncio.run(sync.monitor_phone())
    spawn.assert_not_awaited()


@pytest.mark.parametrize(
    "status,payload,expected",
    [
        (200, {"component": "venom-core", "status": "ok"}, True),
        (503, {"component": "venom-core", "status": "ok"}, False),
        (200, {"component": "other", "status": "ok"}, False),
        (200, {"component": "venom-core", "status": "starting"}, False),
        (0, {}, False),
    ],
)
def test_readiness(monkeypatch, status, payload, expected):
    async def get(self, url):
        if not status:
            raise httpx.ConnectError("offline")
        return httpx.Response(status, json=payload)

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    assert asyncio.run(sync.ready()) is expected


def test_wait_start_lock_and_cancel(database, monkeypatch):
    monkeypatch.setattr(sync, "ready", AsyncMock(side_effect=[False, True]))
    once = AsyncMock()
    monkeypatch.setattr(sync, "sync_once", once)
    delays = []

    async def sleep(seconds):
        delays.append(seconds)
        if len(delays) == 1:
            once.assert_not_awaited()
            await sync.monitor_phone()  # second worker must not start
        else:
            raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(sync.monitor_phone())
    once.assert_awaited_once_with(database)
    assert delays[0] == 15 and 895 < delays[1] <= 900


@pytest.mark.parametrize("code,state", [(10, "offline"), (11, "offline"), (1, "error"), (0, "ok")])
def test_states(database, monkeypatch, code, state):
    proc = Mock(returncode=code)
    data = dict(phone="sample", pilot="{}", screen="events")
    proc.communicate = AsyncMock(return_value=(json.dumps(data).encode(), None))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))
    ingest = Mock(return_value={"samples": 1})
    monkeypatch.setattr(sync, "apply_snapshot", ingest)
    asyncio.run(sync.sync_once(database))
    result = json.loads(database.with_name("heart-rate-status.json").read_text())
    assert result["state"] == state
    assert result["transport"] == "wifi"
    assert ingest.call_count == int(code == 0)


def test_cancel_reader(monkeypatch):
    proc = Mock(returncode=None)
    proc.communicate = AsyncMock(side_effect=asyncio.CancelledError)
    proc.wait = AsyncMock()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(sync.collect())
    proc.kill.assert_called_once()
    proc.wait.assert_awaited_once()


def test_partial_sources(database, monkeypatch):
    monkeypatch.setattr(sync, "import_screen", Mock(side_effect=ValueError))
    monkeypatch.setattr(sync, "import_pilot", Mock(return_value={"errors": 1}))
    monkeypatch.setattr(sync, "import_phone", Mock(return_value={"added": 0}))
    folder = database.parent / "xiaomi-inbox"
    folder.mkdir()
    (folder / "test_hlth_center.csv").touch()
    monkeypatch.setattr(sync, "import_inbox", Mock())
    report = sync.apply_snapshot(database, dict(phone="x", screen="y", pilot="z"))
    assert report == dict(screen="error", pilot="partial", inbox="ok", added=0)
    with pytest.raises(ValueError):
        sync.apply_snapshot(database, dict(phone=None, screen=None, pilot="z"))
    assert sync.import_pilot.call_count == 2


def test_activity_disabled(database, monkeypatch):
    monkeypatch.setenv("VENOM_SMART_HOME_ACTIVITY_ENABLED", "0")
    probe = AsyncMock()
    monkeypatch.setattr(sync, "ready", probe)
    asyncio.run(sync.monitor_phone())
    probe.assert_not_awaited()


def test_pause_during_read(database, monkeypatch):
    async def collect():
        database.with_name("phone-wifi.enabled").unlink()
        return dict(phone="ignored")

    ingest = Mock()
    monkeypatch.setattr(sync, "collect", collect)
    monkeypatch.setattr(sync, "apply_snapshot", ingest)
    asyncio.run(sync.sync_once(database))
    ingest.assert_not_called()
    assert not database.with_name("heart-rate-status.json").exists()


def test_movement_report_independent_of_sample_import(database, monkeypatch):
    ingest = Mock(return_value=2)
    monkeypatch.setattr(sync, "import_movement_reports", ingest)
    monkeypatch.setattr(sync, "import_phone", Mock(return_value={"added": 0}))
    data = dict(phone="x", screen=None, pilot=None, movement="reports")
    assert sync.apply_snapshot(database, data)["movement_reports"] == 2
    ingest.assert_called_once_with(database, "reports")
    ingest.side_effect = ValueError
    assert sync.apply_snapshot(database, data)["movement_reports"] == "error"


@pytest.mark.parametrize("movement", ["x" * 1_000_001, 123], ids=["oversized", "invalid-type"])
def test_invalid_movement_reader_output_preserves_other_sources(database, monkeypatch, movement):
    proc = Mock(returncode=0)
    data = dict(phone="sample", pilot="{}", screen="events", movement=movement)
    proc.communicate = AsyncMock(return_value=(json.dumps(data).encode(), None))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))
    monkeypatch.setattr(sync, "import_phone", Mock(return_value={"samples": 1}))
    monkeypatch.setattr(sync, "import_pilot", Mock(return_value={}))
    monkeypatch.setattr(sync, "import_screen", Mock())
    movement_import = Mock()
    monkeypatch.setattr(sync, "import_movement_reports", movement_import)
    asyncio.run(sync.sync_once(database))
    result = json.loads(database.with_name("heart-rate-status.json").read_text())
    assert result["state"] == "ok"
    assert result["counts"]["movement_reports"] == "error"
    assert result["counts"]["pilot"] == result["counts"]["screen"] == "ok"
    assert result["counts"]["samples"] == 1
    movement_import.assert_not_called()
