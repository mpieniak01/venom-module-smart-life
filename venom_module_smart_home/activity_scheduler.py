"""Opt-in dev sync. Only the running Smart Life API can initiate a Windows read."""

import asyncio
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

import httpx
from venom_core.core.module_data_policy import (
    ensure_module_mutation_allowed,
    resolve_module_state_path,
)

from .activity_insights import import_screen
from .activity_phone import import_movement_reports, import_phone
from .activity_pilot import import_inbox, import_pilot
from .api.activity import activity_enabled

log = logging.getLogger(__name__)
SYSTEM = Path("/mnt/c/Windows/System32")
SHELL = SYSTEM / "WindowsPowerShell/v1.0/powershell.exe"
COMMAND = (
    r"& (Join-Path $env:LOCALAPPDATA 'Venom\SmartLifeUSB\Sync-HeartRate.ps1') "
    "-Collect -WifiOnly; exit $LASTEXITCODE"
)


def enabled(path):
    return (
        os.getenv("WSL_DISTRO_NAME") == "Ubuntu-Venom"
        and activity_enabled()
        and path.resolve() == Path.cwd() / "data/modules/dev/smart_home/activity.sqlite3"
        and path.is_file()
        and path.with_name("phone-wifi.enabled").is_file()
    )


async def ready():
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
            response = await client.get("http://127.0.0.1:8800/healthz")
            return (
                response.status_code == 200
                and response.json().get("component") == "venom-core"
                and response.json().get("status") == "ok"
            )
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


async def collect():
    # A local Windows cwd avoids UNC resolution even during shutdown.
    proc = await asyncio.create_subprocess_exec(
        str(SHELL),
        "-NoProfile",
        "-NonInteractive",
        "-WindowStyle",
        "Hidden",
        "-Command",
        COMMAND,
        cwd=SYSTEM,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(120):
            raw, _ = await proc.communicate()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode in (10, 11):
        return None
    if proc.returncode or not 0 < len(raw) <= 24_000_000:
        raise ValueError("Reader unavailable")
    data = json.loads(raw)
    for key, limit in (
        ("pilot", 8_000_000), ("screen", 2_000_000), ("phone", 2_000_000)
    ):
        value = data[key]
        if value is not None and (not isinstance(value, str) or len(value) > limit):
            raise ValueError("Invalid reader output")
    movement = data.get("movement")
    if movement is not None and (not isinstance(movement, str) or len(movement) > 1_000_000):
        log.warning("Invalid Mi Fitness movement report output")
        data["movement"] = None
        data["movement_error"] = True
    return data


def apply_snapshot(path, data):
    # Independent sources. A partial failure must not discard other available data.
    screen = pilot = "error"
    inbox = "idle"
    if data["screen"]:
        try:
            import_screen(path, data["screen"])
            screen = "ok"
        except Exception:
            log.warning("Screen import failed")
    if data["pilot"]:
        try:
            result = import_pilot(path, data["pilot"].encode())
            pilot = "partial" if result.get("errors") else "ok"
        except Exception:
            log.warning("Pilot import failed")
    folder = path.parent / "xiaomi-inbox"
    if any(folder.glob("*hlth_center*.csv")):
        try:
            import_inbox(path, folder)
            inbox = "ok"
        except Exception:
            inbox = "error"
    movement = {}
    if data.get("movement_error"):
        movement["movement_reports"] = "error"
    elif data.get("movement"):
        try:
            movement["movement_reports"] = import_movement_reports(path, data["movement"])
        except Exception:
            log.warning("Mi Fitness movement report import failed")
            movement["movement_reports"] = "error"
    if not data["phone"]:
        raise ValueError("Missing Mi Fitness records")
    counts = import_phone(path, data["phone"], transport="wifi")
    return dict(counts, pilot=pilot, inbox=inbox, screen=screen, **movement)


def report(path, state, counts=None):
    target = path.with_name("heart-rate-status.json")
    tmp = target.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(
            dict(time=datetime.now(UTC).isoformat(), state=state, transport="wifi", counts=counts)
        ),
        encoding="utf-8",
    )
    tmp.replace(target)


async def sync_once(path):
    ensure_module_mutation_allowed(module_id="smart_home", operation_name="activity_import")
    try:
        data = await collect()
        if not enabled(path):
            return
        if data is None:
            report(path, "offline")
            return
        counts = await asyncio.to_thread(apply_snapshot, path, data)
        report(path, "ok", counts)
    except Exception as exc:
        log.warning("Phone sync failed (%s)", type(exc).__name__)
        report(path, "error")


async def monitor_phone():
    if os.getenv("WSL_DISTRO_NAME") != "Ubuntu-Venom":
        return
    import fcntl

    path = resolve_module_state_path(module_id="smart_home", file_name="activity.sqlite3")
    if not enabled(path):
        return
    with path.with_name("phone-wifi.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        while enabled(path):
            if not await ready():
                await asyncio.sleep(15)
                continue
            start = asyncio.get_running_loop().time()
            try:
                await sync_once(path)
            except Exception as exc:
                log.warning("Phone scheduler unavailable (%s)", type(exc).__name__)
            await asyncio.sleep(max(1, start + 900 - asyncio.get_running_loop().time()))
