from __future__ import annotations

import asyncio
from contextlib import suppress
from pathlib import Path
from threading import Event
from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from venom_core.services.module_runtime import include_isolated_router

from venom_module_smart_home.api import ha_startup, smart_home


@pytest.mark.parametrize(
    "flag,configured,permitted,expected",
    [
        ("false", True, True, False),
        ("true", False, True, False),
        ("true", True, False, False),
        ("true", True, True, True),
    ],
)
def test_module_lifespan_starts_only_configured_enabled_smart_home(
    monkeypatch, flag, configured, permitted, expected
):
    monkeypatch.setenv("NEXT_PUBLIC_FEATURE_SMART_HOME", flag)
    reached = Event()
    completed = Event()

    def load_config():
        completed.set()
        if not configured:
            raise HTTPException(503)
        config = smart_home.SmartHomeConfig(
            devices=[smart_home.DeviceConfig(entity_id="switch.lampka", name="Lampka")],
        )
        return config, "test-token"

    def allow_start(**_kwargs):
        if not permitted:
            completed.set()
            raise PermissionError

    async def start(_client):
        reached.set()
        completed.set()

    monkeypatch.setattr(smart_home, "ensure_module_mutation_allowed", allow_start)
    monkeypatch.setattr(smart_home, "load_config", load_config)
    monkeypatch.setattr(smart_home, "start_home_assistant", start)
    app = FastAPI()
    record = {"state": "loaded"}
    include_isolated_router(app, smart_home.router, record)
    with TestClient(app) as client:
        assert client.get("/openapi.json").status_code == 200
        if flag == "true":
            assert (reached if expected else completed).wait(timeout=2)
        assert reached.is_set() == expected
        assert record["state"] == "loaded"


def test_reachable_home_assistant_skips_docker(monkeypatch):
    docker = Mock(side_effect=AssertionError("Docker is not needed"))
    monkeypatch.setattr(ha_startup, "which", docker)

    async def probe():
        transport = httpx.MockTransport(lambda _request: httpx.Response(200))
        async with httpx.AsyncClient(
            base_url="http://localhost/api/", transport=transport
        ) as client:
            await ha_startup.start_home_assistant(client)

    asyncio.run(probe())
    docker.assert_not_called()


@pytest.mark.parametrize("engine", ["windows-cold", "windows-ready", "native"])
def test_starts_the_existing_home_assistant_container(monkeypatch, engine):
    windows = engine.startswith("windows")
    monkeypatch.setattr(
        ha_startup, "which", lambda name: name if (name == "docker.exe") == windows else None
    )
    destination = (
        ("docker.exe", "--context", "desktop-linux")
        if windows
        else (
            "docker",
            "--host",
            "unix:///var/run/docker.sock",
        )
    )
    command = AsyncMock()
    monkeypatch.setattr(ha_startup, "_docker", command)
    expected = []
    results = []
    if windows:
        expected.append(call(*destination, "info", "--format", "{{.ServerVersion}}"))
        results.append(TimeoutError() if engine == "windows-cold" else (True, "ready"))
    if engine == "windows-cold":
        expected.append(call("docker.exe", "desktop", "start", "--timeout", "45", timeout=48))
        results.append((True, ""))
    expected.extend(
        [
            call(
                *destination,
                "container",
                "inspect",
                "--format",
                "{{.State.Running}}",
                "home-assistant",
            ),
            call(*destination, "container", "start", "home-assistant"),
        ]
    )
    results.extend([(True, "false"), (True, "home-assistant")])
    command.side_effect = results

    async def probe():
        def offline(request):
            raise httpx.ConnectError("offline", request=request)

        async with httpx.AsyncClient(
            base_url="http://localhost/api/", transport=httpx.MockTransport(offline)
        ) as client:
            await ha_startup.start_home_assistant(client)

    asyncio.run(probe())
    assert command.await_args_list == expected


@pytest.mark.parametrize("result", [(False, ""), (True, "true")])
def test_missing_or_running_container_is_not_started(monkeypatch, result):
    monkeypatch.setattr(ha_startup, "which", lambda name: name if name == "docker" else None)
    docker = AsyncMock(return_value=result)
    monkeypatch.setattr(ha_startup, "_docker", docker)
    asyncio.run(ha_startup._start_container())
    assert docker.await_count == 1
    assert "inspect" in docker.await_args.args


NATIVE_CONFIG = ha_startup.NativeHomeAssistantConfig(
    executable=Path("/opt/ha/bin/hass"),
    config_dir=Path("/opt/ha/config"),
)


def test_native_config_uses_native_process_without_docker(monkeypatch):
    config = smart_home.SmartHomeConfig(
        devices=[smart_home.DeviceConfig(entity_id="switch.lampka", name="Lampka")],
        native_home_assistant=NATIVE_CONFIG,
    )
    native = AsyncMock()
    docker = AsyncMock()
    monkeypatch.setattr(smart_home, "ensure_module_mutation_allowed", Mock())
    monkeypatch.setattr(smart_home, "load_config", lambda: (config, "test-token"))
    monkeypatch.setattr(smart_home, "run_native_home_assistant", native)
    monkeypatch.setattr(smart_home, "start_home_assistant", docker)

    asyncio.run(smart_home.start_configured_home_assistant())

    native.assert_awaited_once()
    assert native.await_args.args[1] == NATIVE_CONFIG
    docker.assert_not_awaited()


def test_native_start_leaves_existing_home_assistant_running(monkeypatch):
    process = AsyncMock()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", process)
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.return_value = httpx.Response(401)

    asyncio.run(ha_startup.run_native_home_assistant(client, NATIVE_CONFIG))

    process.assert_not_awaited()


def test_native_process_stops_on_venom_shutdown(monkeypatch, tmp_path):
    native_config = NATIVE_CONFIG.model_copy(update={"config_dir": tmp_path})
    monkeypatch.setattr(ha_startup, "which", lambda _name: "/usr/bin/setpriv")
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.side_effect = httpx.ConnectError("unavailable")

    async def probe():
        started = asyncio.Event()
        stopped = asyncio.Event()
        process = Mock(returncode=None)

        async def wait():
            started.set()
            await stopped.wait()
            return 0

        process.wait = wait
        process.terminate.side_effect = stopped.set
        launch = AsyncMock(return_value=process)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)

        startup = asyncio.create_task(ha_startup.run_native_home_assistant(client, native_config))
        await asyncio.wait_for(started.wait(), timeout=1)
        startup.cancel()
        with pytest.raises(asyncio.CancelledError):
            await startup

        assert launch.await_args.args == (
            "/bin/sh", "-c", 'umask 077; exec "$@"', "sh",
            "/usr/bin/setpriv", "--pdeathsig", "TERM",
            "/opt/ha/bin/hass", "--config", str(tmp_path),
        )
        assert launch.await_args.kwargs["cwd"] == tmp_path
        process.terminate.assert_called_once()
        process.kill.assert_not_called()

    asyncio.run(probe())



def test_native_process_runs_under_uvloop(tmp_path):
    uvloop = pytest.importorskip("uvloop")
    executable = tmp_path / "hass-test"
    ready = tmp_path / "ready"
    executable.write_text("#!/bin/sh\n: > ready\nexec /bin/sleep 30\n")
    executable.chmod(0o700)
    config = ha_startup.NativeHomeAssistantConfig(executable=executable, config_dir=tmp_path)
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.side_effect = httpx.ConnectError("unavailable")

    async def probe():
        startup = asyncio.create_task(ha_startup.run_native_home_assistant(client, config))
        try:
            async with asyncio.timeout(2):
                while not ready.is_file():
                    if startup.done():
                        await startup
                        pytest.fail("Native HA exited before starting")
                    await asyncio.sleep(0.01)
            assert ready.stat().st_mode & 0o777 == 0o600
        finally:
            startup.cancel()
            with suppress(asyncio.CancelledError):
                await startup

    uvloop.run(probe())
