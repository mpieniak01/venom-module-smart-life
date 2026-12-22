from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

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


def test_unavailable_home_assistant_state_preserves_the_shared_preview(monkeypatch):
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
            assert not closed
        power = "off"
        await camera.update(None, datetime.now(timezone.utc))
        assert camera.view.status == "camera_off"
        assert closed == [True]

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
