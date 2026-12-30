from __future__ import annotations

import asyncio
import base64
import json
from contextlib import aclosing, asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from venom_core.api import transport_access

from venom_module_smart_home.api import camera_analysis, smart_home

CAMERA = "switch.monitoring"
EVENT = "event.monitoring_key_area"
JPEG = bytes.fromhex("ffd8ff00ffd9")
ROOT = "/api/v1/smart-home/devices/switch.monitoring/camera-analysis"


def monitor() -> camera_analysis.CameraMonitor:
    return camera_analysis.CameraMonitor(
        camera_analysis.CameraAnalysisConfig(
            event_entity_id=EVENT, rtsp_url="rtsp://127.0.0.1:18554/camera",
        ),
        CAMERA,
    )


@pytest.mark.parametrize("stream", [
    "https://127.0.0.1:18554/cam",
    "rtsp://example.com:18554/cam",
    "rtsp://user:password@127.0.0.1:18554/cam",
    "rtsp://127.0.0.1:18554/",
])
def test_analysis_requires_an_explicit_loopback_rtsp_source(stream):
    with pytest.raises(ValueError, match="loopback RTSP"):
        camera_analysis.CameraAnalysisConfig(event_entity_id=EVENT, rtsp_url=stream)


def test_fresh_event_runs_once_and_turning_off_discards_the_frame(monkeypatch):
    camera = monitor()
    now = datetime.now(timezone.utc)
    state = {"power": "on", "event_time": now - timedelta(minutes=1), "calls": 0}
    encoded = base64.b64encode(JPEG).decode()

    def handle(request):
        if request.url.path.endswith(CAMERA):
            return httpx.Response(200, json={"state": state["power"]})
        assert request.url.path.endswith(EVENT)
        return httpx.Response(200, json={
            "state": state["event_time"].isoformat(),
            "attributes": {"event_type": "Key Area Human"},
        })

    async def capture(config):
        assert config is camera.config
        state["calls"] += 1
        return JPEG

    async def classify(image):
        assert image == encoded
        return "readable"

    monkeypatch.setattr(camera_analysis, "capture_jpeg", capture)
    monkeypatch.setattr(camera_analysis, "read_with_gemma", classify)

    async def verify():
        async with httpx.AsyncClient(
            base_url="http://ha/", transport=httpx.MockTransport(handle),
        ) as client:
            armed = now - timedelta(seconds=2)
            await camera.update(client, armed)
            assert camera.view.status == "waiting"
            state["event_time"] = now
            await camera.update(client, armed)
            assert camera.view.status == "ready"
            assert camera.view.readability == "readable"
            assert camera.view.image == encoded
            assert camera.view.event_at == now
            await camera.update(client, armed)
            assert state["calls"] == 1
            state["power"] = "off"
            await camera.update(client, armed)
            assert camera.view.status == "camera_off"
            assert camera.view.image is None

    asyncio.run(verify())


def test_unavailable_home_assistant_state_retires_the_unconfirmed_preview(monkeypatch):
    camera = monitor()
    closed = []

    class Live:
        async def close(self):
            closed.append(True)

    camera.live = Live()
    power = "unknown"

    async def read(_client, entity):
        return {"state": power if entity == CAMERA else "unknown"}

    monkeypatch.setattr(camera, "read_state", read)

    async def verify():
        nonlocal power
        for power in ("unknown", "unavailable"):
            await camera.update(None, datetime.now(timezone.utc))
            assert camera.view.status == "ha_unavailable"
            assert closed
        power = "off"
        await camera.update(None, datetime.now(timezone.utc))
        assert camera.view.status == "camera_off"
        assert len(closed) == 3

    asyncio.run(verify())


@pytest.mark.parametrize("failure", ["stream_error", "model_error"])
def test_worker_exposes_distinct_failure_states(failure, monkeypatch):
    camera = monitor()
    now = datetime.now(timezone.utc)

    async def capture(_config):
        if failure == "stream_error":
            raise TimeoutError
        return JPEG

    async def classify(_image):
        raise ValueError

    monkeypatch.setattr(camera_analysis, "capture_jpeg", capture)
    monkeypatch.setattr(camera_analysis, "read_with_gemma", classify)

    async def verify():
        async with httpx.AsyncClient(
            base_url="http://ha/", transport=httpx.MockTransport(
                lambda _request: httpx.Response(200, json={"state": "on"}),
            ),
        ) as client:
            await camera.analyze_event(client, "Key Area Human", now)
            assert camera.view.status == failure
            assert (camera.view.image is not None) == (failure == "model_error")

    asyncio.run(verify())


def test_preview_state_and_events_distinguish_power_and_fresh_frames(monkeypatch):
    from venom_module_smart_home.api import camera_live

    monkeypatch.setenv("SMART_LIFE_CAMERA_AUTO_PREVIEW", "true")
    monkeypatch.setattr(camera_live, "PREVIEW_FRESH_SECONDS", 0.05)
    monkeypatch.setattr(smart_home, "PREVIEW_FRESH_SECONDS", 0.05)
    camera = camera_analysis.CameraMonitor(
        camera_analysis.CameraAnalysisConfig(
            event_entity_id=EVENT, snapshot_executable="/camera", snapshot_config="/config",
            live_view=True,
        ), CAMERA,
    )
    live = camera.live
    assert live is not None
    ready = asyncio.Event()

    async def produce(preview):
        ready.set()
        await asyncio.Future()

    monkeypatch.setattr(live, "_produce", produce)
    monitors = {CAMERA: camera}

    async def exercise():
        feed = smart_home.camera_preview_events(monitors)
        async with asyncio.timeout(2), aclosing(feed) as events:
            async def next_state():
                event = await anext(events)
                return json.loads(event.removeprefix("data: "))[0]

            state = await next_state()
            assert state["available"] is None and state["enabled"] is None
            assert not state["streaming"] and not state["active"] and state["reason"] == "unknown"
            camera.set_power_state("off")
            state = await next_state()
            assert state["available"] is True and state["enabled"] is False
            assert state["reason"] == "powered_off"
            camera.set_power_state("on")
            state = await next_state()
            assert state["enabled"] and state["managed"] and not state["streaming"]
            live.maintain_preview()
            await ready.wait()
            state = await next_state()
            assert state["active"] and not state["streaming"]
            preview = live._preview
            assert preview is not None
            preview.publish(JPEG)
            state = await next_state()
            assert state["streaming"] and state["frame_age_seconds"] is not None
            assert state["reason"] == "live"
            signaled = camera.preview_status_event
            preview.publish(JPEG)
            assert not signaled.is_set()
            state = await next_state()
            assert state["active"] and not state["streaming"] and state["reason"] == "frame_expired"
            preview.publish(JPEG)
            assert (await next_state())["streaming"]
            assert smart_home.preview_states(monitors)[0].streaming
            camera.set_power_state("off")
            assert smart_home.preview_states(monitors)[0].frame_age_seconds is None
            assert not smart_home.preview_states(monitors)[0].streaming
            await live.close()
            state = await next_state()
            assert state["enabled"] is False and not state["streaming"] and not state["active"]

    asyncio.run(exercise())


def test_camera_status_socket_is_same_origin_and_reports_cache_changes_to_all_viewers(monkeypatch):
    monkeypatch.delenv("NEXT_PUBLIC_FEATURE_SMART_HOME", raising=False)
    app = FastAPI()
    app.add_middleware(transport_access.TransportAccessMiddleware)
    app.include_router(smart_home.router)
    camera = camera_analysis.CameraMonitor(
        camera_analysis.CameraAnalysisConfig(
            event_entity_id=EVENT, snapshot_executable="/camera", snapshot_config="/config",
            live_view=True,
        ), CAMERA,
    )
    app.state.smart_life_camera_monitors = {CAMERA: camera}
    path = "ws://localhost:3300/api/v1/smart-home/camera-previews/ws"
    lan_path = path.replace("localhost", "192.168.10.44")
    monkeypatch.setattr(transport_access, "SETTINGS", SimpleNamespace(
        VENOM_OPERATOR_ACCESS="trusted_lan",
        VENOM_LAN_ORIGINS="http://localhost:3300,http://192.168.10.44:3300",
    ))
    origin = {"origin": "http://localhost:3300"}
    lan = {
        "host": "192.168.10.44:3300", "origin": "http://192.168.10.44:3300",
        "x-venom-proxy": "1", "x-venom-shared-entry": "1",
        "x-venom-client-address": "192.168.10.81",
    }

    async def connect(url, headers, peer="127.0.0.1"):
        host = url.split("/")[2]
        headers = {"host": host, **headers}
        requests = asyncio.Queue()
        replies = asyncio.Queue()
        scope = {
            "type": "websocket", "scheme": "ws", "path": "/api/v1/smart-home/camera-previews/ws",
            "root_path": "", "query_string": b"", "client": (peer, 1), "server": (host, 3300),
            "headers": [(key.encode(), value.encode()) for key, value in headers.items()],
            "subprotocols": [],
        }
        await requests.put({"type": "websocket.connect"})
        task = asyncio.create_task(app(scope, requests.get, replies.put))
        return requests, replies, task

    async def message(replies):
        return await asyncio.wait_for(replies.get(), timeout=1)

    async def reject(url, headers, peer="127.0.0.1"):
        _, replies, task = await connect(url, headers, peer)
        assert (await message(replies))["code"] == 1008
        await task

    async def verify():
        await reject(path, {})
        await reject(path, {"origin": "http://outside.test"})
        await reject(lan_path, {**lan, "origin": origin["origin"]})
        await reject(lan_path, lan, "192.168.10.81")
        first = await connect(path, origin)
        second = await connect(lan_path, lan)
        try:
            for _, replies, _ in (first, second):
                assert (await message(replies))["type"] == "websocket.accept"
            assert (await message(first[1])) == (await message(second[1]))
            camera.set_power_state("on")
            state = await message(first[1])
            assert json.loads(state["text"])[0]["enabled"] is True
            assert state == await message(second[1])
        finally:
            for requests, _, task in (first, second):
                await requests.put({"type": "websocket.disconnect", "code": 1000})
                await asyncio.wait_for(task, timeout=1)

    asyncio.run(verify())


def test_api_serves_only_the_frame_matching_the_result():
    app = FastAPI()
    app.include_router(smart_home.router)
    app.dependency_overrides[smart_home.smart_home_request] = lambda: None
    camera = monitor()
    now = datetime.now(timezone.utc)
    camera.view = camera_analysis.CameraAnalysisView(
        status="ready", captured_at=now, image=base64.b64encode(JPEG).decode(),
        readability="readable",
    )
    app.state.smart_life_camera_monitors = {CAMERA: camera}
    client = TestClient(app)
    metadata = client.get(ROOT)
    assert metadata.status_code == 200
    assert "image" not in metadata.json()
    assert metadata.headers["cache-control"] == "private, no-store"
    old = client.get(ROOT + "/frame", params={"captured_at": (now - timedelta(1)).isoformat()})
    assert old.status_code == 404
    frame = client.get(ROOT + "/frame", params={"captured_at": now.isoformat()})
    assert frame.content == JPEG
    assert frame.headers["content-type"] == "image/jpeg"
    assert frame.headers["cache-control"] == "private, no-store"
    assert client.get(ROOT.replace(CAMERA, "switch.other")).status_code == 404



@pytest.mark.parametrize("configured", [
    {},
    {"snapshot_executable": "/opt/venom/c500-snapshot"},
    {"snapshot_executable": "c500-snapshot", "snapshot_config": "/etc/venom/camera.json"},
    {
        "snapshot_executable": "/opt/venom/c500-snapshot",
        "snapshot_config": "/etc/venom/camera.json",
        "rtsp_url": "rtsp://127.0.0.1:18554/camera",
    },
])
def test_rejects_missing_or_ambiguous_snapshot_source(configured):
    with pytest.raises(ValueError):
        camera_analysis.CameraAnalysisConfig(event_entity_id=EVENT, **configured)


def test_direct_camera_decodes_adapter_output_without_rtsp(monkeypatch):
    cfg = camera_analysis.CameraAnalysisConfig(
        event_entity_id=EVENT,
        snapshot_executable="/opt/venom/c500-snapshot",
        snapshot_config="/etc/venom/camera.json",
    )
    calls = []
    raw = bytes.fromhex("000000014001")

    async def execute(*args, data=None, timeout=20):
        calls.append((args, data, timeout))
        return raw if len(calls) == 1 else JPEG

    monkeypatch.setattr(camera_analysis, "capture_process", execute)
    assert asyncio.run(camera_analysis.capture_jpeg(cfg)) == JPEG
    assert calls[0] == (("/opt/venom/c500-snapshot", "/etc/venom/camera.json"), None, 20)
    command, data, timeout = calls[1]
    assert ("hevc", "-i", "pipe:0") == command[6:9]
    assert data == raw and timeout == 8


def test_power_observation_ignores_stale_read_and_closes_only_its_camera(monkeypatch):
    monkeypatch.setenv("SMART_LIFE_CAMERA_AUTO_PREVIEW", "true")
    config = camera_analysis.CameraAnalysisConfig(
        event_entity_id=EVENT, snapshot_executable="/camera",
        snapshot_config="/config", live_view=True,
    )
    first = camera_analysis.CameraMonitor(config, CAMERA)
    second = camera_analysis.CameraMonitor(config, "switch.second")
    async def produce(preview):
        preview.publish(JPEG)
        await asyncio.Future()

    for camera in (first, second):
        monkeypatch.setattr(camera.live, "_produce", produce)

    async def exercise():
        await first.observe_power("on")
        await second.observe_power("on")
        providers = {CAMERA: first, "switch.second": second}
        try:
            async with asyncio.timeout(1):
                while not (first.live.preview_frame_age and second.live.preview_frame_age):
                    await asyncio.sleep(0)
            revision = first.power_revision
            first.view = camera_analysis.CameraAnalysisView(status="ready", image="stale")
            await first.observe_power("off")
            assert not await first.observe_power("on", revision)
            assert first.view.image is None
            assert not first.live.preview_active
            states = smart_home.preview_states(providers)
            assert not states[0].streaming and states[0].enabled is False
            assert states[1].streaming and states[1].enabled is True
            await first.observe_power("on")
            assert first.view.status == "waiting"
            async with asyncio.timeout(1):
                while not first.live.preview_active:
                    await asyncio.sleep(0)
            await first.observe_power("unavailable")
            assert not first.live.preview_active
            assert smart_home.preview_states(providers)[0].reason == "unavailable"
        finally:
            await first.live.close()
            await second.live.close()

    asyncio.run(exercise())


def test_power_listener_resynchronizes_after_conflicting_command(monkeypatch):
    camera = monitor()
    reads = 0

    async def read(_client, entity):
        nonlocal reads
        if entity == CAMERA:
            reads += 1
            if reads == 1:
                await camera.observe_power("on")
            return {"state": "off"}
        return {"attributes": {}}

    monkeypatch.setattr(camera, "read_state", read)

    async def exercise():
        await camera.observe_power("off")
        await camera.update(None, datetime.now(timezone.utc))
        assert camera.power_state == "off"
        assert reads == 2

    asyncio.run(exercise())


def test_power_command_updates_shared_state_only_on_confirmation(monkeypatch):
    camera = monitor()
    device = SimpleNamespace(entity_id=CAMERA)
    monkeypatch.setattr(smart_home, "load_config", lambda: (None, "token"))
    monkeypatch.setattr(smart_home, "configured_device", lambda *_: device)
    monkeypatch.setattr(smart_home, "configured_camera_monitor", lambda *_: camera)
    confirmed = False
    async def apply(*_args):
        return SimpleNamespace(confirmed=confirmed)

    monkeypatch.setattr(smart_home, "apply_power", apply)

    async def exercise():
        nonlocal confirmed
        await camera.observe_power("off")
        await smart_home.set_power(CAMERA, smart_home.PowerRequest(state="on"), None)
        assert camera.power_state == "off"
        confirmed = True
        await smart_home.set_power(CAMERA, smart_home.PowerRequest(state="on"), None)
        assert camera.power_state == "on"
        await smart_home.set_power(CAMERA, smart_home.PowerRequest(state="off"), None)
        assert camera.power_state == "off"

    asyncio.run(exercise())


@pytest.mark.parametrize("read_fails", [False, True])
def test_confirmed_power_command_reconciles_with_newer_ha_observation(monkeypatch, read_fails):
    camera = monitor()
    device = SimpleNamespace(entity_id=CAMERA)
    started = {state: asyncio.Event() for state in ("on", "off")}
    complete = {state: asyncio.Event() for state in ("on", "off")}
    reads = []

    monkeypatch.setattr(smart_home, "load_config", lambda: (None, "token"))
    monkeypatch.setattr(smart_home, "configured_device", lambda *_: device)
    monkeypatch.setattr(smart_home, "configured_camera_monitor", lambda *_: camera)

    async def apply(_device, _token, target):
        started[target].set()
        await complete[target].wait()
        return SimpleNamespace(confirmed=True)

    @asynccontextmanager
    async def client(_token):
        yield object()

    async def read(_client, entity):
        reads.append(entity)
        if read_fails:
            raise smart_home.HTTPException(502)
        return "off", {}

    monkeypatch.setattr(smart_home, "apply_power", apply)
    monkeypatch.setattr(smart_home, "home_assistant_client", client)
    monkeypatch.setattr(smart_home, "read_entity", read)

    async def exercise():
        await camera.observe_power("off")
        on = asyncio.create_task(
            smart_home.set_power(CAMERA, smart_home.PowerRequest(state="on"), None)
        )
        off = asyncio.create_task(
            smart_home.set_power(CAMERA, smart_home.PowerRequest(state="off"), None)
        )
        await started["on"].wait()
        await asyncio.sleep(0)
        assert not started["off"].is_set()
        complete["on"].set()
        await on
        assert camera.power_state == "on"
        await started["off"].wait()
        await camera.observe_power("unavailable")
        complete["off"].set()
        await off
        assert camera.power_state == (None if read_fails else "off")
        assert reads == [CAMERA]
        assert camera.view.image is None

    asyncio.run(exercise())


def test_power_off_interrupts_background_analysis_without_delayed_publication(monkeypatch):
    camera = monitor()
    started = asyncio.Event()
    async def analyze(*_):
        started.set()
        await asyncio.Future()

    now = datetime.now(timezone.utc)
    async def read(_client, entity):
        if entity == CAMERA:
            return {"state": "on"}
        return {"state": now.isoformat(), "attributes": {"event_type": "Key Area Human"}}

    monkeypatch.setattr(camera, "analyze_event", analyze)
    monkeypatch.setattr(camera, "read_state", read)

    async def exercise():
        await camera.update(None, now - timedelta(seconds=1), background=True)
        await started.wait()
        task = camera.analysis_task
        await camera.observe_power("off")
        assert task.cancelled()
        assert camera.analysis_task is None and camera.pending_analysis is None
        assert camera.view.status == "camera_off" and camera.view.image is None

    asyncio.run(exercise())
