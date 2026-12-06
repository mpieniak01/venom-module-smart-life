from __future__ import annotations

import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from venom_module_smart_home.api import smart_home

CAMERA = "switch.monitoring"
ROOT = "/api/v1/smart-home/devices/" + CAMERA + "/camera-control"


@pytest.fixture
def camera_client(monkeypatch):
    camera = smart_home.DeviceConfig(
        entity_id=CAMERA,
        name="Monitoring",
        device_type="camera",
        camera_control=smart_home.CameraControlConfig(
            presets="text.positions",
            active_preset="number.position",
            patrol="switch.patrol",
            patrol_mode="select.patrol",
            human_tracking="switch.tracking",
            recording_mode="select.recording",
        ),
    )
    other = smart_home.DeviceConfig(
        entity_id="switch.other",
        name="Druga kamera",
        device_type="camera",
    )
    config = smart_home.SmartHomeConfig(devices=[camera, other])
    monkeypatch.setattr(smart_home, "load_config", lambda: (config, "local-test-token"))
    states = {
        CAMERA: "on",
        "text.positions": json.dumps(
            [
                {"idx": 1, "name": "Biurko", "pos": [1, 2]},
                {"idx": 3, "name": "Drzwi"},
                {"idx": True, "name": "Invalid"},
                {"idx": 99, "name": "Invalid"},
                {"idx": 3, "name": "Duplicate"},
            ]
        ),
        "number.position": "1.0",
        "switch.patrol": "off",
        "select.patrol": "Panoramic Cruise",
        "select.recording": "Motion Record",
        "switch.tracking": "off",
    }
    options = {
        "select.patrol": ["Panoramic Cruise", "Fixed Point Cruise", "Unexpected"],
        "select.recording": ["No Record", "Motion Record", "All Record", "Unexpected"],
    }
    calls = []

    def handle(request):
        path = request.url.path
        if request.method == "POST":
            body = json.loads(request.content)
            calls.append((path, body))
            if "value" in body:
                value = str(body["value"])
            elif "option" in body:
                value = body["option"]
            else:
                value = path.rsplit("_", 1)[-1]
            states[body["entity_id"]] = value
            return httpx.Response(200, json=[])
        id_ = path.rsplit("/", 1)[-1]
        return httpx.Response(
            200,
            json={
                "state": states[id_],
                "attributes": {"options": options[id_]} if id_ in options else {},
            },
        )

    monkeypatch.setattr(
        smart_home,
        "home_assistant_client",
        lambda _token: httpx.AsyncClient(
            base_url="http://ha/api/",
            transport=httpx.MockTransport(handle),
        ),
    )
    app = FastAPI()
    app.include_router(smart_home.router)
    app.dependency_overrides[smart_home.smart_home_request] = lambda: None
    return TestClient(app), states, calls


def test_lists_saved_positions_and_current_modes_without_coordinates(camera_client):
    client, _, calls = camera_client
    response = client.get(ROOT)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json() == {
        "camera_on": True,
        "presets": [{"id": 1, "name": "Biurko"}, {"id": 3, "name": "Drzwi"}],
        "active_preset": 1,
        "preset_available": True,
        "patrol": False,
        "patrol_mode": "Panoramic Cruise",
        "patrol_modes": ["Panoramic Cruise", "Fixed Point Cruise"],
        "human_tracking": False,
        "recording_mode": "Motion Record",
        "recording_modes": ["No Record", "Motion Record", "All Record"],
    }
    assert calls == []


@pytest.mark.parametrize(
    ("command", "service", "body", "updated"),
    [
        (
            {"action": "preset", "position": 3},
            "number/set_value",
            {"entity_id": "number.position", "value": 3},
            ("active_preset", 3),
        ),
        (
            {"action": "patrol", "enabled": True},
            "switch/turn_on",
            {"entity_id": "switch.patrol"},
            ("patrol", True),
        ),
        (
            {"action": "human_tracking", "enabled": True},
            "switch/turn_on",
            {"entity_id": "switch.tracking"},
            ("human_tracking", True),
        ),
        (
            {"action": "recording_mode", "mode": "All Record"},
            "select/select_option",
            {"entity_id": "select.recording", "option": "All Record"},
            ("recording_mode", "All Record"),
        ),
        (
            {"action": "patrol_mode", "mode": "Fixed Point Cruise"},
            "select/select_option",
            {"entity_id": "select.patrol", "option": "Fixed Point Cruise"},
            ("patrol_mode", "Fixed Point Cruise"),
        ),
    ],
)
def test_commands_are_bound_to_the_configured_camera(
    camera_client, command, service, body, updated
):
    client, _, calls = camera_client
    response = client.post(ROOT, json=command)
    assert response.status_code == 200
    assert response.json()["confirmed"] is True
    key, value = updated
    assert response.json()["state"][key] == value
    assert calls == [("/api/services/" + service, body)]


def test_rejects_unsaved_positions_and_unavailable_camera(camera_client):
    client, states, calls = camera_client
    assert client.post(ROOT, json={"action": "preset", "position": 2}).status_code == 422
    assert client.post(ROOT, json={"action": "preset", "position": True}).status_code == 422
    states["number.position"] = "unavailable"
    assert client.post(ROOT, json={"action": "preset", "position": 3}).status_code == 409
    states[CAMERA] = "off"
    assert client.post(ROOT, json={"action": "patrol", "enabled": True}).status_code == 409
    assert client.get(ROOT.replace(CAMERA, "switch.other")).status_code == 404
    assert not calls
