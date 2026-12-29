from __future__ import annotations

import asyncio
import json
from asyncio import run
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from venom_core.api import transport_access

from venom_module_smart_home.api import (
    automation_gateway,
    automation_runtime,
    automations,
    smart_home,
)
from venom_module_smart_home.automation_models import Observation, PurifierState, RunRecord
from venom_module_smart_home.automation_store import AutomationStore
from venom_module_smart_home.conversation import create_provider

LIGHT = "light.lampka"
VACUUM = "vacuum.robot"
ROOT = "/api/v1/smart-home/devices"
ORIGIN = {"Origin": "http://localhost:3300"}


@pytest.fixture
def smart_home_client(tmp_path, monkeypatch):
    (tmp_path / "smart-home.token").write_text("test-token")
    (tmp_path / "smart-home.json").write_text(json.dumps({"devices": [
        {"entity_id": LIGHT, "name": "Lampka", "power_control": True,
         "conversation_aliases": ["Światło na biurku"]},
        {"entity_id": VACUUM, "name": "Odkurzacz"},
        {"entity_id": "switch.purifier", "name": "Oczyszczacz", "power_control": True,
         "purifier": {"mode": "select.purifier",
                      "sensors": {"filter_life": "sensor.purifier_filter"}}},
    ]}))
    monkeypatch.setattr(smart_home, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(smart_home, "resolve_module_state_path", lambda **_: tmp_path / "home.db")

    home = {"state": "off", "commands": [], "confirm": True, "mode": "Manual"}

    def handle(request):
        assert request.headers["Authorization"] == "Bearer test-token"
        if home.get("error"):
            return httpx.Response(home["error"])
        if "/history/period/" in request.url.path:
            home["history_request"] = request.url.path, dict(request.url.params)
            return httpx.Response(200, json=home.get("history", []))
        if request.method == "POST":
            home["commands"].append((request.url.path, json.loads(request.content)))
            if home.get("reject_app") and request.url.path.endswith("select_option"):
                return httpx.Response(500)
            if home["confirm"]:
                data = json.loads(request.content)
                if "/services/vacuum/" in request.url.path:
                    action = request.url.path.split("/")[-1]
                    home["vacuum_state"] = {
                        "start": "cleaning", "pause": "paused",
                        "stop": "idle", "return_to_base": "returning",
                    }[action]
                elif data.get("entity_id") == "switch.outlet":
                    home["outlet_state"] = request.url.path.split("_")[-1]
                elif request.url.path.endswith("/number/set_value"):
                    states = home.setdefault("detail_states", {})
                    states[data["entity_id"]] = {"state": str(data["value"])}
                elif data.get("entity_id") == "select.vacuum":
                    home["detail_states"]["select.vacuum"]["state"] = data["option"]
                elif request.url.path.endswith(("/media_player/turn_on", "/media_player/turn_off")):
                    command = request.url.path.rsplit("_", 1)[-1]
                    home["detail_states"][data["entity_id"]]["state"] = command
                elif request.url.path.endswith("/media_player/volume_mute"):
                    home["detail_states"][data["entity_id"]]["attributes"]["is_volume_muted"] = (
                        data["is_volume_muted"]
                    )
                elif any(
                    f"/services/{domain}/" in request.url.path
                    for domain in ("media_player", "script", "remote")
                ):
                    pass
                elif request.url.path.endswith("select_option"):
                    home["mode"] = data["option"]
                else:
                    home["state"] = request.url.path.removesuffix("/").split("_")[-1]
                    attrs = home.setdefault("light_attributes", {})
                    if "brightness_pct" in data:
                        attrs["brightness"] = round(data["brightness_pct"] * 255 / 100)
                    for key in ["brightness", "rgb_color", "color_temp_kelvin", "effect"]:
                        if key in data:
                            attrs[key] = data[key]
            return httpx.Response(200, json=[])
        if request.url.path.endswith(VACUUM) and "vacuum_state" in home:
            return httpx.Response(200, json={
                "state": home["vacuum_state"],
                "attributes": {"supported_features": home["vacuum_features"]},
            })
        if request.url.path.endswith("switch.outlet"):
            return httpx.Response(200, json={"state": home.get("outlet_state", "off")})
        extra_state = home.get("detail_states", {}).get(request.url.path.split("/")[-1])
        if extra_state is not None:
            return httpx.Response(200, json=extra_state)
        if request.url.path.endswith(LIGHT):
            return httpx.Response(200, json={
                "state": home["state"], "attributes": home.get("light_attributes", {}),
            })
        if request.url.path.endswith("switch.purifier"):
            return httpx.Response(200, json={"state": "on"})
        if request.url.path.endswith("select.purifier"):
            return httpx.Response(200, json={
                "state": home["mode"], "attributes": {"options": ["Auto", "Manual"]},
            })
        if request.url.path.endswith("sensor.purifier_filter"):
            return httpx.Response(200, json={
                "state": "0", "attributes": {"unit_of_measurement": "%"},
            })
        return httpx.Response(404)

    monkeypatch.setattr(
        smart_home,
        "home_assistant_client",
        lambda token: httpx.AsyncClient(
            base_url="http://127.0.0.1:8123/api/",
            headers={"Authorization": f"Bearer {token}"},
            transport=httpx.MockTransport(handle),
        ),
    )
    app = FastAPI()
    app.add_middleware(transport_access.TransportAccessMiddleware)
    app.include_router(smart_home.router)
    with TestClient(app, base_url="http://localhost:3300", client=("127.0.0.1", 1)) as client:
        yield client, home


def test_reports_live_state_and_missing_entity(smart_home_client):
    client, _ = smart_home_client
    response = client.get(ROOT)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert [device["state"] for device in response.json()] == ["off", "unavailable", "on"]


def test_only_configured_light_can_change_state(smart_home_client):
    client, home = smart_home_client
    url = f"{ROOT}/{LIGHT}/power"
    assert client.post(url, json={"state": "on"}).status_code == 403
    vacuum = client.post(f"{ROOT}/{VACUUM}/power", headers=ORIGIN, json={"state": "on"})
    assert vacuum.status_code == 403
    unknown = client.post(f"{ROOT}/light.other/power", headers=ORIGIN, json={"state": "on"})
    assert unknown.status_code == 404

    for state in ("on", "on", "off"):
        result = client.post(url, headers=ORIGIN, json={"state": state})
        assert result.status_code == 200
        assert result.json()["confirmed"] is True
        assert result.json()["device"]["state"] == state
    assert home["commands"] == [
        ("/api/services/light/turn_on", {"entity_id": LIGHT}),
        ("/api/services/light/turn_off", {"entity_id": LIGHT}),
    ]


def test_unconfirmed_command_returns_observed_state(smart_home_client):
    client, home = smart_home_client
    home["confirm"] = False
    result = client.post(f"{ROOT}/{LIGHT}/power", headers=ORIGIN, json={"state": "on"})
    assert result.status_code == 200
    assert result.json()["confirmed"] is False
    assert result.json()["device"]["state"] == "off"


def test_rejected_backend_credentials_are_not_exposed(smart_home_client):
    client, home = smart_home_client
    home["error"] = 401
    result = client.get(ROOT)
    assert result.status_code == 502
    assert result.json() == {"detail": "home_assistant_auth"}


@pytest.mark.parametrize("actor,command", [
    ("chat", "włącz lampkę"),
    ("chat", "/dom wlacz lampke"),
    ("voice", "Włącz Lampka."),
    ("voice", "Proszę, zapal światło na biurku."),
    ("chat", "zapal swiatlo na biurku"),
])
def test_conversation_uses_same_power_action(smart_home_client, actor, command):
    _, home = smart_home_client
    provider = create_provider(None)
    turn = SimpleNamespace(actor=actor, operator_access=True)
    assert provider.accepts(command, turn)
    assert run(provider.handle(command, turn)) == "Włączono urządzenie „Lampka”."
    assert run(provider.handle(command, turn)) == "Włączono urządzenie „Lampka”."
    assert run(provider.handle("Czy lampka świeci?", turn)) == (
        "Urządzenie „Lampka” jest włączone."
    )
    assert run(provider.handle("/dom zgas lampke", turn)) == "Wyłączono urządzenie „Lampka”."
    assert home["commands"] == [
        ("/api/services/light/turn_on", {"entity_id": LIGHT}),
        ("/api/services/light/turn_off", {"entity_id": LIGHT}),
    ]


def test_conversation_requires_access_and_exact_target(smart_home_client):
    _, home = smart_home_client
    provider = create_provider(None)
    accepted = SimpleNamespace(actor="chat", operator_access=True)
    assert "zaufanego panelu" in run(provider.handle(
        "włącz lampkę", SimpleNamespace(actor="voice", operator_access=False)
    ))
    for text in ("nie włącz lampki", "włącz lampkę?!", "włącz mapkę", "„włącz lampkę”"):
        assert not provider.accepts(text, accepted)
    assert "Podaj nazwę" in run(provider.handle("/dom włącz mapkę", accepted))
    assert "Użyj np." in run(provider.handle("/dom", accepted))
    assert "nie ma włączonego" in run(provider.handle("/dom włącz Odkurzacz", accepted))
    assert home["commands"] == []


def test_conversation_distinguishes_unconfirmed_power(smart_home_client):
    _, home = smart_home_client
    provider = create_provider(None)
    home["confirm"] = False
    turn = SimpleNamespace(actor="chat", operator_access=True)
    assert "nie jest potwierdzony" in run(provider.handle("włącz lampkę", turn))
    assert len(home["commands"]) == 1


def test_conversation_never_switches_a_device_on_alias_collision(smart_home_client):
    _, home = smart_home_client
    config_path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(config_path.read_text())
    config["devices"][2]["conversation_aliases"] = ["Lampkę"]
    config_path.write_text(json.dumps(config))
    turn = SimpleNamespace(actor="chat", operator_access=True)
    result = run(create_provider(None).handle("włącz lampkę", turn))
    assert "kilku urządzeń" in result
    assert home["commands"] == []


def test_conversation_reads_and_sets_lights_with_the_panel_ranges(smart_home_client):
    _, home = smart_home_client
    provider = create_provider(None)
    turn = SimpleNamespace(actor="voice", operator_access=True)
    home["state"] = "on"
    home["light_attributes"] = {
        "supported_color_modes": ["rgb", "color_temp"], "brightness": 128,
        "min_color_temp_kelvin": 1700, "max_color_temp_kelvin": 6500,
        "effect_list": ["Color", "Day"],
    }
    assert "jasność 50%" in run(provider.handle("/dom stan lampka", turn))
    caps = run(provider.handle("/dom mozliwosci lampki", turn))
    assert "1700–6500 K" in caps and "Color, Day" in caps
    for text in (
        "ustaw jasność lampki na czterdzieści procent",
        "ustaw temperature barwowa lampki na trzy tysiace czterysta kelwinow",
        "ustaw kolor lampki na niebieski", "/dom ustaw efekt Lampka na day",
    ):
        assert provider.accepts(text, turn)
        assert "Potwierdzono" in run(provider.handle(text, turn))
    assert [payload for _, payload in home["commands"]] == [
        {"entity_id": LIGHT, "brightness_pct": 40},
        {"entity_id": LIGHT, "color_temp_kelvin": 3400},
        {"entity_id": LIGHT, "rgb_color": [0, 0, 255]},
        {"entity_id": LIGHT, "effect": "Day"},
    ]
    for text in (
        "/dom jasność lampki -20%", "/dom jasność lampki – 20%",
        "/dom jasność lampki 101%", "/dom jasność lampki 30%?",
        "/dom temperatura lampki 7000 K", "/dom kolor lampki na 300, 0, 0",
        "/dom kolor lampki na szary", "/dom efekt lampki na nieznany",
    ):
        assert "Potwierdzono" not in run(provider.handle(text, turn))
    assert len(home["commands"]) == 4


def test_conversation_reuses_vacuum_and_air_purifier_controls(smart_home_client):
    _, home = smart_home_client
    path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(path.read_text())
    config["devices"][1].update(vacuum_control=True, vacuum_mode="select.vacuum", details=[
        {"entity_id": "sensor.battery", "name": "Akumulator", "unit": "%"},
    ])
    path.write_text(json.dumps(config))
    home["vacuum_state"] = "docked"
    home["vacuum_features"] = 8192 | 4 | 8 | 16
    home["detail_states"] = {
        "select.vacuum": {
            "state": "Vacuuming", "attributes": {"options": ["Vacuuming", "Mopping"]},
        },
        "sensor.battery": {"state": "41"},
    }
    provider = create_provider(None)
    turn = SimpleNamespace(actor="chat", operator_access=True)
    status = run(provider.handle("odczyty odkurzacza", turn))
    assert "w bazie" in status and "Akumulator: 41 %" in status
    assert "Żywotność filtra: 0 %" in run(provider.handle("stan Oczyszczacz", turn))
    assert "czynności odkurzacza" in run(provider.handle("/dom co może Odkurzacz?", turn))
    assert "bieżącym stanie odkurzacza" in run(provider.handle("zatrzymaj odkurzacz", turn))
    for text, fragment in (
        ("ustaw tryb odkurzacza na mopowanie", "mopowanie"),
        ("uruchom odkurzacz", "sprząta"),
        ("wstrzymaj odkurzacz", "wstrzymane"),
        ("odeślij odkurzacz do bazy", "wraca do bazy"),
        ("ustaw tryb oczyszczacza na automatyczny", "automatyczny"),
    ):
        assert provider.accepts(text, turn)
        assert fragment in run(provider.handle(text, turn))
    assert [path.rsplit("/", 1)[-1] for path, _ in home["commands"]] == [
        "select_option", "start", "pause", "return_to_base", "select_option",
    ]


def test_conversation_reuses_tv_allowlist_and_configured_scenes(smart_home_client):
    _, home = smart_home_client
    tv, apps, remote = "media_player.tv", "select.tv_apps", "remote.tv"
    path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(path.read_text())
    config["devices"].append({
        "entity_id": tv, "name": "Philips TV", "power_control": True,
        "television": {"apps": apps, "app_allowlist": ["Netflix"], "remote": remote,
                       "music_script": "script.tv_music"},
    })
    config["scenes"] = {"evening": {"name": "Wieczór", "entity_id": "scene.evening"}}
    path.write_text(json.dumps(config))
    home["detail_states"] = {
        tv: {
            "state": "playing",
            "attributes": {"supported_features": 1416, "is_volume_muted": False},
        },
        apps: {"state": "unknown", "attributes": {"options": ["Netflix", "Disney+"]}},
        remote: {"state": "on"},
        "scene.evening": {"state": "unknown"},
    }
    provider = create_provider(None)
    turn = SimpleNamespace(actor="chat", operator_access=True)
    assert "Philips TV" in run(provider.handle("/dom urządzenia", turn))
    assert "Wieczór" in run(provider.handle("/dom sceny", turn))
    assert "Netflix" in run(provider.handle("/dom możliwości telewizora", turn))
    assert "Wybierz jedną" in run(provider.handle("uruchom aplikację disney+ na telewizorze", turn))
    for text in (
        "pogłośnij telewizor", "uruchom aplikację Netflix na Philips TV",
        "/dom pilot Philips TV ok",
        "odtwórz muzykę na telewizorze", "włącz scenę wieczor",
    ):
        assert provider.accepts(text, turn)
        assert "przyjął" in run(provider.handle(text, turn))
    assert "Potwierdzono" in run(provider.handle("wycisz telewizor", turn))
    assert "Dźwięk jest wyciszony" in run(provider.handle("stan Philips TV", turn))
    assert [path for path, _ in home["commands"]] == [
        "/api/services/media_player/volume_up", "/api/services/select/select_option",
        "/api/services/remote/send_command", "/api/services/script/tv_music",
        "/api/services/scene/turn_on", "/api/services/media_player/volume_mute",
    ]



def test_light_features_validation_and_commands(smart_home_client):
    client, home = smart_home_client
    home["light_attributes"] = {
        "supported_color_modes": ["rgb", "color_temp"],
        "brightness": 128,
        "min_color_temp_kelvin": 1700,
        "max_color_temp_kelvin": 6500,
    }
    details = client.get(ROOT).json()[0]["light"]
    assert details["brightness_pct"] == 50
    assert details["rgb_supported"] is True
    assert details["max_kelvin"] == 6500

    url = f"{ROOT}/{LIGHT}/light"
    response = client.post(url, headers=ORIGIN, json={"kind": "rgb", "value": [20, 40, 60]})
    assert response.status_code == 409
    home["state"] = "on"
    for payload in [
        {"kind": "temperature", "value": 7000},
        {"kind": "brightness", "value": 0},
        {"kind": "rgb", "value": [10, 300, 10]},
        {"kind": "rgb", "value": [10, 30, 10], "kelvin": 3000},
    ]:
        assert client.post(url, headers=ORIGIN, json=payload).status_code == 422
    assert home["commands"] == []

    for kind, value, key in [
        ("rgb", [20, 40, 60], "rgb_color"),
        ("brightness", 30, "brightness_pct"),
        ("temperature", 4000, "color_temp_kelvin"),
    ]:
        response = client.post(url, headers=ORIGIN, json={"kind": kind, "value": value})
        assert response.status_code == 200
        assert response.json()["confirmed"] is True
        assert home["commands"][-1] == ("/api/services/light/turn_on", {
            "entity_id": LIGHT, key: value,
        })

    assert client.post(
        f"{ROOT}/{VACUUM}/light", headers=ORIGIN, json={"kind": "brightness", "value": 30},
    ).status_code == 403


def test_purifier_uses_configured_mode_and_reports_zero_filter(smart_home_client):
    client, home = smart_home_client
    data = client.get(ROOT).json()[2]["purifier"]
    assert data["measurements"]["filter_life"] == {"state": "0", "unit": "%"}
    assert data["mode"] == "Manual"
    url = f"{ROOT}/switch.purifier/purifier-mode"
    assert client.post(url, headers=ORIGIN, json={"mode": "bad"}).status_code == 422
    response = client.post(url, headers=ORIGIN, json={"mode": "Auto"})
    assert response.json()["confirmed"] is True
    assert response.json()["device"]["purifier"]["mode"] == "Auto"
    assert home["commands"][-1] == (
        "/api/services/select/select_option", {"entity_id": "select.purifier", "option": "Auto"},
    )
    assert client.post(
        f"{ROOT}/{LIGHT}/purifier-mode", headers=ORIGIN, json={"mode": "Auto"},
    ).status_code == 403


def test_history_filters_and_keeps_stable_series_names(smart_home_client):
    client, home = smart_home_client
    date = "2026-12-03T17:00:00+00:00"
    home["history"] = [
        [{"entity_id": "sensor.purifier_filter", "last_changed": date, "state": "0"},
         {"last_changed": date, "state": "1"}],
        [{"entity_id": LIGHT, "last_changed": date, "state": "on"}],
    ]
    url = "/api/v1/smart-home/history"
    response = client.get(url, params={"device_id": "switch.purifier", "range": "7d"})
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert [item["kind"] for item in response.json()] == ["filter_life"]
    assert len(response.json()[0]["points"]) == 2

    path, query_params = home["history_request"]
    assert query_params["filter_entity_id"] == (
        "switch.purifier,select.purifier,sensor.purifier_filter"
    )
    start = datetime.fromisoformat(path.rsplit("/", 1)[-1])
    end = datetime.fromisoformat(query_params["end_time"])
    assert end - start == timedelta(days=7)
    assert query_params["skip_initial_state"] == "true"

    assert client.get(url, params={"device_id": "light.other"}).status_code == 404
    assert client.get(url, params={"device_id": LIGHT, "range": "30d"}).status_code == 422
    home["history"] = []
    assert client.get(url, params={"device_id": LIGHT}).json() == []
    home["error"] = 503
    assert client.get(url, params={"device_id": LIGHT}).status_code == 502


def test_raw_brightness_requires_exact_maximum(smart_home_client):
    client, home = smart_home_client
    home["state"] = "on"
    home["light_attributes"] = {"supported_color_modes": ["brightness"], "brightness": 254}
    light = client.get(ROOT).json()[0]["light"]
    assert light["brightness"] == 254
    assert light["brightness_pct"] == 99

    url = f"{ROOT}/{LIGHT}/light"
    home["confirm"] = False
    pending = client.post(url, headers=ORIGIN, json={"kind": "brightness_raw", "value": 255})
    assert pending.status_code == 200
    assert pending.json()["confirmed"] is False
    home["confirm"] = True
    maximum = client.post(url, headers=ORIGIN, json={"kind": "brightness_raw", "value": 255})
    assert maximum.json()["confirmed"] is True
    assert maximum.json()["device"]["light"]["brightness_pct"] == 100
    assert home["commands"][-1][1] == {"entity_id": LIGHT, "brightness": 255}


def test_group_and_scene_confirmation_requires_matching_members(smart_home_client, monkeypatch):
    client, home = smart_home_client
    config_file = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(config_file.read_text())
    config["devices"][0]["brightness_members"] = ["light.other_member"]
    config["scenes"] = {
        "max": {"name": "Max", "lights": {LIGHT: {"state": "on", "brightness": 255}}},
    }
    config_file.write_text(json.dumps(config))
    home["state"] = "on"
    home["light_attributes"] = {"supported_color_modes": ["brightness"], "brightness": 255}
    entity_reader = smart_home.read_entity
    member_brightness = 186

    async def read_entity(client, entity):
        if entity == "light.other_member":
            return "on", {"brightness": member_brightness}
        return await entity_reader(client, entity)

    monkeypatch.setattr(smart_home, "read_entity", read_entity)
    light = client.get(ROOT).json()[0]["light"]
    assert light["member_brightness"] == {"light.other_member": 186}
    result = client.post(f"{ROOT}/{LIGHT}/light", headers=ORIGIN,
                         json={"kind": "brightness_raw", "value": 255})
    assert result.status_code == 200
    assert result.json()["confirmed"] is False

    home["confirm"] = False
    url = "/api/v1/smart-home/scenes/max/activate"
    response = client.post(url, headers=ORIGIN)
    assert response.status_code == 200
    assert response.json() == {
        "accepted": True, "confirmed": False, "confirmed_targets": 0, "total_targets": 1,
    }
    member_brightness = 255
    assert client.post(url, headers=ORIGIN).json()["confirmed"] is True


def test_outlet_uses_switch_services(smart_home_client):
    client, home = smart_home_client
    path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(path.read_text())
    config["devices"].append({
        "entity_id": "switch.outlet", "name": "Outlet", "power_control": True,
    })
    path.write_text(json.dumps(config))
    url = f"{ROOT}/switch.outlet/power"
    for state in ("on", "off"):
        result = client.post(url, headers=ORIGIN, json={"state": state})
        assert result.status_code == 200
        assert result.json()["confirmed"] is True
        assert home["commands"][-1] == (
            f"/api/services/switch/turn_{state}", {"entity_id": "switch.outlet"},
        )


def test_vacuum_uses_supported_actions_in_the_current_state(smart_home_client):
    client, home = smart_home_client
    url = f"{ROOT}/{VACUUM}/vacuum"
    assert client.post(url, headers=ORIGIN, json={"action": "start"}).status_code == 403
    path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(path.read_text())
    config["devices"][1]["vacuum_control"] = True
    path.write_text(json.dumps(config))
    home["vacuum_state"] = "docked"
    home["vacuum_features"] = 8192 | 4 | 8 | 16
    assert client.get(ROOT).json()[1]["vacuum_actions"] == ["start"]
    assert client.post(url, headers=ORIGIN, json={"action": "stop"}).status_code == 422
    assert client.post(url, json={"action": "start"}).status_code == 403
    assert client.post(url, headers=ORIGIN, json={"action": "send_command"}).status_code == 422
    assert home["commands"] == []

    for action, state in (("start", "cleaning"), ("pause", "paused"), ("start", "cleaning"),
                          ("stop", "idle"), ("return_to_base", "returning")):
        result = client.post(url, headers=ORIGIN, json={"action": action})
        assert result.status_code == 200
        assert result.json()["device"]["state"] == state
        assert result.json()["confirmed"] is True
        assert home["commands"][-1] == (f"/api/services/vacuum/{action}", {"entity_id": VACUUM})

    home["vacuum_state"] = "cleaning"
    home["vacuum_features"] = 8
    assert client.get(ROOT).json()[1]["vacuum_actions"] == ["stop"]
    assert client.post(url, headers=ORIGIN, json={"action": "pause"}).status_code == 422
    home["vacuum_state"] = "unavailable"
    assert client.post(url, headers=ORIGIN, json={"action": "stop"}).status_code == 409


def test_device_details_only_return_configured_readings(smart_home_client):
    client, home = smart_home_client
    path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(path.read_text())
    config["devices"][0]["details"] = [
        {"entity_id": "sensor.power", "name": "Power"},
        {"entity_id": "sensor.missing", "name": "Missing"},
    ]
    path.write_text(json.dumps(config))
    home["detail_states"] = {
        LIGHT: {"state": "on", "last_changed": "2026-12-03T08:30:00+00:00",
                "attributes": {"color_mode": "rgb", "effect": "Color", "private": "ignored"}},
        "sensor.power": {"state": "0", "attributes": {"unit_of_measurement": "W"}},
        "sensor.hidden": {"state": "5", "attributes": {"unit_of_measurement": "W"}},
    }

    response = client.get(f"{ROOT}/{LIGHT}/details")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "vacuum_map": None,
        "state": "on", "last_changed": "2026-12-03T08:30:00+00:00", "last_updated": None,
        "color_mode": "rgb", "effect": "Color",
        "readings": [
            {"entity_id": "sensor.power", "name": "Power", "state": "0", "unit": "W"},
            {"entity_id": "sensor.missing", "name": "Missing",
             "state": "unavailable", "unit": None},
        ],
    }
    assert client.get(f"{ROOT}/light.other/details").status_code == 404
    assert client.get(f"{ROOT}/sensor.hidden/details").status_code == 422


def test_history_adds_allowlisted_readings_events_and_daily_energy(smart_home_client, monkeypatch):
    client, home = smart_home_client
    path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(path.read_text())
    config["devices"][0].update(
        energy_sensor="sensor.energy",
        details=[
            {"entity_id": "event.motion", "name": "Motion", "history": True},
            {"entity_id": "sensor.power", "name": "Power", "history": True, "chart": True,
             "unit": "W"},
            {"entity_id": "sensor.hidden", "name": "Only in details"},
        ],
    )
    path.write_text(json.dumps(config))
    event = datetime.now(timezone.utc) - timedelta(minutes=10)
    stale = (event - timedelta(days=2)).isoformat()
    stamp = event.isoformat()
    home["history"] = [
        [{"entity_id": "event.motion", "last_changed": stamp, "state": stamp},
         {"last_changed": stamp, "state": stamp}, {"last_changed": stamp, "state": stale},
         {"last_changed": stamp, "state": "unknown"}],
        [{"entity_id": "sensor.power", "last_changed": stamp, "state": "12"}],
        [{"entity_id": "sensor.hidden", "last_changed": stamp, "state": "99"}],
    ]

    async def statistics(token, entity, start, end):
        assert token == "test-token" and entity == "sensor.energy"
        assert start < event < end
        return [{"start": int(event.timestamp() * 1000), "change": 0}, {"change": None}]

    monkeypatch.setattr(smart_home, "daily_energy", statistics)
    response = client.get("/api/v1/smart-home/history", params={"device_id": LIGHT})
    assert response.status_code == 200
    motion, power, energy = response.json()
    assert motion["kind"] == "event" and len(motion["points"]) == 1
    assert motion["points"][0]["state"] == "detected"
    assert power["chart"] and power["unit"] == "W" and power["label"] == "Power"
    assert energy["unit"] == "kWh" and energy["points"][0]["state"] == "0"
    assert "sensor.hidden" not in home["history_request"][1]["filter_entity_id"]


def test_controls_only_effects_and_vacuum_modes_reported_by_home_assistant(smart_home_client):
    client, home = smart_home_client
    home["state"] = "on"
    home["light_attributes"] = {"supported_color_modes": ["rgb"], "effect_list": ["Color", "Day"]}
    result = client.post(f"{ROOT}/{LIGHT}/light", headers=ORIGIN,
                         json={"kind": "effect", "value": "Day"})
    assert result.status_code == 200 and result.json()["confirmed"]
    invalid = client.post(f"{ROOT}/{LIGHT}/light", headers=ORIGIN,
                          json={"kind": "effect", "value": "Other"})
    assert invalid.status_code == 422

    path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(path.read_text())
    config["devices"][1].update(vacuum_control=True, vacuum_mode="select.vacuum")
    path.write_text(json.dumps(config))
    home["vacuum_state"] = "docked"
    home["vacuum_features"] = 8192
    home["detail_states"] = {
        "select.vacuum": {"state": "Vacuuming", "attributes": {"options": ["Vacuuming", "Mopping"]}}
    }
    url = f"{ROOT}/{VACUUM}/vacuum-mode"
    assert client.post(url, headers=ORIGIN, json={"mode": "Unknown"}).status_code == 422
    result = client.post(url, headers=ORIGIN, json={"mode": "Mopping"})
    assert result.status_code == 200 and result.json()["confirmed"]
    home["vacuum_state"] = "cleaning"
    assert client.post(url, headers=ORIGIN, json={"mode": "Vacuuming"}).status_code == 409
    assert home["commands"][-1] == (
        "/api/services/select/select_option", {"entity_id": "select.vacuum", "option": "Mopping"},
    )


def test_lists_and_activates_only_configured_scenes(smart_home_client):
    client, home = smart_home_client
    home["confirm"] = False
    home["detail_states"] = {"scene.native": {"state": "unknown"}}
    path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(path.read_text())
    ceiling = "light.ceiling"
    config["devices"].append({"entity_id": ceiling, "name": "Żyrandol", "power_control": True})
    config["scenes"] = {
        "native": {
            "name": "Native", "entity_id": "scene.native", "description": "Ustawienia na noc.",
        },
        "evening": {
            "name": "Evening",
            "lights": {
                LIGHT: {"state": "on", "brightness": 64, "color_temp_kelvin": 2700},
                ceiling: {"state": "off"},
            },
        },
        "outside": {"name": "Outside", "lights": {"light.other": {"state": "on"}}},
    }
    path.write_text(json.dumps(config))
    url = "/api/v1/smart-home/scenes"
    response = client.get(url)
    assert response.headers["cache-control"] == "no-store"
    native, evening, outside = response.json()
    assert [item["available"] for item in (native, evening, outside)] == [True, True, False]
    assert native["description"] == "Ustawienia na noc." and native["lights"] == []
    assert evening["lights"] == [
        {
            "entity_id": LIGHT, "name": "Lampka", "state": "on",
            "brightness": 64, "brightness_pct": 25, "color_temp_kelvin": 2700,
        },
        {
            "entity_id": ceiling, "name": "Żyrandol", "state": "off",
            "brightness": None, "brightness_pct": None, "color_temp_kelvin": None,
        },
    ]
    assert outside["lights"][0]["entity_id"] == "light.other"
    assert home["commands"] == []
    assert client.post(url + "/missing/activate", headers=ORIGIN).status_code == 404
    assert client.post(url + "/outside/activate", headers=ORIGIN).status_code == 403
    assert client.post(url + "/native/activate").status_code == 403
    photo = client.post(url + "/evening/activate", headers=ORIGIN).json()
    assert photo == {
        "accepted": True, "confirmed": False, "confirmed_targets": 0, "total_targets": 2,
    }
    assert client.post(url + "/native/activate", headers=ORIGIN).json() == {"accepted": True}
    assert home["commands"] == [
        ("/api/services/scene/apply", {"entities": {
            LIGHT: {"state": "on", "brightness": 64, "color_temp_kelvin": 2700},
            ceiling: {"state": "off"},
        }}),
        ("/api/services/scene/turn_on", {"entity_id": "scene.native"}),
    ]


def test_scene_edit_is_shared_and_checks_revision_and_origin(smart_home_client):
    client, home = smart_home_client
    url = "/api/v1/smart-home/scenes"
    home["light_attributes"] = {"supported_color_modes": ["color_temp"]}
    assert client.get(url + "/capabilities").json() == [{
        "entity_id": LIGHT, "name": "Lampka", "brightness": True, "color_temperature": True,
    }]
    definition = {"name": "Noc", "lights": {LIGHT: {
        "state": "on", "brightness": 89, "color_temp_kelvin": 2700,
    }}}
    assert client.post(url, json={"id": "noc", **definition}).status_code == 403
    created = client.post(url, headers=ORIGIN, json={"id": "noc", **definition})
    assert created.status_code == 201
    assert created.json()["revision"] == 1
    assert created.json()["lights"][0]["brightness"] == 89
    changed = {"revision": 1, **definition, "name": "Kino"}
    assert client.put(url + "/noc", json=changed).status_code == 403
    assert client.put(url + "/noc", headers=ORIGIN, json=changed).json()["revision"] == 2
    assert client.put(url + "/noc", headers=ORIGIN, json=changed).status_code == 409
    assert client.get(url + "/export").json()["scenes"]["noc"]["name"] == "Kino"
    assert client.delete(url + "/noc?revision=2").status_code == 403
    assert client.delete(url + "/noc?revision=1", headers=ORIGIN).status_code == 409
    assert client.delete(url + "/noc?revision=2", headers=ORIGIN).status_code == 204
    assert client.get(url).json() == []


def test_scene_inventory_rejects_duplicate_entities_with_distinct_keys(smart_home_client):
    client, _ = smart_home_client
    path = smart_home.CONFIG_DIR / "smart-home.json"
    cfg = json.loads(path.read_text())
    cfg["devices"].append({**cfg["devices"][0], "device_id": "duplicate_light"})
    path.write_text(json.dumps(cfg))
    response = client.get("/api/v1/smart-home/scenes")
    assert response.status_code == 503
    assert response.json()["detail"] == "not_configured"


def test_scene_conversation_skips_an_unavailable_library(smart_home_client, monkeypatch):
    def unavailable(_config):
        raise HTTPException(503, detail="scene_store_unavailable")

    monkeypatch.setattr(smart_home, "configured_scenes", unavailable)
    provider = create_provider(None)
    turn = SimpleNamespace(actor="chat", operator_access=True)
    assert not provider.accepts("uruchom scenę noc", turn)
    assert provider.accepts("/dom uruchom scenę noc", turn)


def test_scene_definition_survives_change_of_transport_entity(smart_home_client):
    client, home = smart_home_client
    path = smart_home.CONFIG_DIR / "smart-home.json"
    cfg = json.loads(path.read_text())
    cfg["devices"][0]["device_id"] = "salon_lampka"
    cfg["scenes"] = {"noc": {"name": "Noc", "lights": {LIGHT: {"state": "off"}}}}
    path.write_text(json.dumps(cfg))
    url = "/api/v1/smart-home/scenes"
    assert client.get(url).json()[0]["lights"][0]["entity_id"] == "salon_lampka"
    cfg["devices"][0]["entity_id"] = "light.nowy_adapter"
    cfg["scenes"] = {}
    path.write_text(json.dumps(cfg))
    assert client.get(url).json()[0]["lights"][0]["entity_id"] == "salon_lampka"
    assert client.post(url + "/noc/activate", headers=ORIGIN).json()["accepted"]
    assert home["commands"][-1][1] == {"entities": {"light.nowy_adapter": {"state": "off"}}}


def test_live_stream_subscribes_only_to_configured_entities(smart_home_client, monkeypatch):
    client, _ = smart_home_client
    _automation_config()
    async def changes(token, ids):
        assert token == "test-token"
        assert LIGHT in ids and "select.purifier" in ids and "sensor.purifier_filter" in ids
        assert {"number.level", "sensor.purifier_rpm"} <= set(ids)
        assert "light.other" not in ids
        yield "event: ready\ndata: {}\n\n"
        yield "event: change\ndata: {}\n\n"

    monkeypatch.setattr(smart_home, "state_changes", changes)
    response = client.get("/api/v1/smart-home/events")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: change" in response.text


@pytest.mark.parametrize(
    ("scheme", "port", "legacy_core"),
    [("http", 3300, False), ("https", 3443, False), ("http", 3300, True)],
)
def test_trusted_lan_access_requires_verified_proxy_and_same_origin(
    smart_home_client, monkeypatch, scheme, port, legacy_core
):
    if legacy_core:
        monkeypatch.delattr(transport_access, "is_same_origin_request", raising=False)
    elif scheme == "https" and not hasattr(transport_access, "is_same_origin_request"):
        pytest.skip("HTTPS origin validation requires the paired Venom core update")
    client, home = smart_home_client
    host = f"192.168.10.44:{port}"
    origin = f"{scheme}://{host}"
    operator_settings = SimpleNamespace(
        VENOM_OPERATOR_ACCESS="trusted_lan",
        VENOM_LAN_ORIGINS=f"{origin},http://localhost:3300",
    )
    monkeypatch.setattr(transport_access, "SETTINGS", operator_settings)
    headers = {
        "Host": host, "X-Venom-Proxy": "1", "X-Venom-Shared-Entry": "1",
        "X-Venom-Client-Address": "192.168.10.81",
    }
    power = f"{ROOT}/{LIGHT}/power"
    assert client.get(ROOT, headers=headers).status_code == 200
    assert client.get(ROOT, headers={**headers, "Host": "other.test:3300"}).status_code == 403
    assert client.get(ROOT, headers={**headers, "Origin": "http://other.test"}).status_code == 403
    assert client.post(power, headers=headers, json={"state": "on"}).status_code == 403
    cross_origin = client.post(power, headers={**headers, **ORIGIN}, json={"state": "on"})
    assert cross_origin.json() == {"detail": "same_origin_required"}
    assert home["commands"] == []

    result = client.post(power, headers={**headers, "Origin": origin}, json={"state": "on"})
    assert result.status_code == 200 and result.json()["confirmed"]
    assert home["commands"] == [("/api/services/light/turn_on", {"entity_id": LIGHT})]

    with TestClient(client.app, base_url=origin, client=("192.168.10.81", 1)) as direct:
        response = direct.get(ROOT, headers=headers)
    assert response.status_code == 403
    assert response.json()["detail"] == {"reason_code": "OPERATOR_ACCESS_DENIED"}

    operator_settings.VENOM_OPERATOR_ACCESS = "secure"
    assert client.get(ROOT, headers=headers).status_code == 403
    assert client.get(ROOT, headers={"Host": "outside.test"}).status_code == 403
    assert client.get(ROOT).status_code == 200


def test_television_controls_only_configured_entities(smart_home_client):
    client, home = smart_home_client
    tv = "media_player.tv"
    apps = "select.tv_apps"
    remote = "remote.tv"
    config_path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(config_path.read_text())
    config["devices"].append({
        "entity_id": tv, "name": "Philips",
        "television": {"apps": apps, "remote": remote, "music_script": "script.tv_music"},
    })
    config["devices"][-1]["television"]["app_allowlist"] = ["Netflix", "YouTube", "Missing"]
    config["devices"][-1]["television"]["ambilight"] = LIGHT
    config["devices"][-1]["television"]["youtube_player"] = "media_player.tv_youtube"
    config_path.write_text(json.dumps(config))
    home["detail_states"] = {
        tv: {
            "state": "buffering",
            "attributes": {"supported_features": 1032, "is_volume_muted": False},
        },
        apps: {
            "state": "unknown",
            "attributes": {"options": ["YouTube", "Disney+", "Netflix", None]},
        },
        remote: {"state": "off"},
    }
    observed = client.get(ROOT).json()[-1]["television"]
    assert observed == {
        "volume_step": True, "muted": False, "apps": ["Netflix", "YouTube"],
        "music": True, "remote": True, "youtube_link": True, "ambilight": LIGHT,
        "power": {"state": "on", "can_turn_on": False, "can_turn_off": False},
    }

    url = f"{ROOT}/{tv}/television"
    assert client.post(url, json={"action": "music"}).status_code == 403
    assert client.post(
        f"{ROOT}/{LIGHT}/television", json={"action": "volume_up"}, headers=ORIGIN,
    ).status_code == 403
    assert client.post(
        url, json={"action": "app", "option": "Disney+"}, headers=ORIGIN).status_code == 422
    assert client.post(
        url, json={"action": "music", "entity_id": "script.other"}, headers=ORIGIN,
    ).status_code == 422
    for payload in (
        {"action": "volume_down"},
        {"action": "app", "option": "Netflix"},
        {"action": "music"},
        {"action": "youtube_link", "url": "https://www.youtube.com/live/qJi_J_xg-Ro?si=test"},
        {"action": "remote", "key": "ok"},
    ):
        result = client.post(url, json=payload, headers=ORIGIN)
        assert result.status_code == 200 and result.json()["accepted"]
        assert not result.json()["confirmed"]

    assert client.post(
        url, json={"action": "remote", "key": "Standby"}, headers=ORIGIN,
    ).status_code == 422
    mute = client.post(url, json={"action": "mute", "muted": True}, headers=ORIGIN).json()
    assert mute["accepted"] and mute["confirmed"] and mute["device"]["television"]["muted"]
    assert home["commands"] == [
        ("/api/services/media_player/volume_down", {"entity_id": tv}),
        ("/api/services/select/select_option", {"entity_id": apps, "option": "Netflix"}),
        ("/api/services/script/tv_music", {}),
        ("/api/services/media_player/play_media", {
            "entity_id": "media_player.tv_youtube",
            "media_content_type": "video",
            "media_content_id": "qJi_J_xg-Ro",
        }),
        ("/api/services/remote/send_command", {"entity_id": remote, "command": "Confirm"}),
        ("/api/services/media_player/volume_mute", {"entity_id": tv, "is_volume_muted": True}),
    ]

    home["confirm"] = False
    pending = client.post(url, json={"action": "mute", "muted": False}, headers=ORIGIN).json()
    assert pending["accepted"] and not pending["confirmed"]

    home["detail_states"][tv]["state"] = "off"
    home["detail_states"][apps]["state"] = "unavailable"
    home["detail_states"][remote]["state"] = "unavailable"
    assert client.get(ROOT).json()[-1]["television"] == {
        "volume_step": False, "muted": None, "apps": [], "music": True, "remote": False,
        "youtube_link": True, "ambilight": LIGHT,
        "power": {"state": "off", "can_turn_on": False, "can_turn_off": False},
    }
    assert client.post(
        url, json={"action": "volume_up"}, headers=ORIGIN,
    ).status_code == 422
    assert client.post(
        url, json={"action": "remote", "key": "ok"}, headers=ORIGIN,
    ).status_code == 422
    home["detail_states"][apps]["state"] = "unknown"
    home["reject_app"] = True
    failure = client.post(url, json={"action": "app", "option": "Netflix"}, headers=ORIGIN)
    assert failure.status_code == 502
    assert failure.json() == {"detail": "television_app_launch_failed"}


def test_television_power_requires_opt_in_and_supported_direction(smart_home_client):
    client, home = smart_home_client
    tv = "media_player.tv"
    config_path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(config_path.read_text())
    config["devices"].append({"entity_id": tv, "name": "Philips", "television": {}})
    config_path.write_text(json.dumps(config))
    home["detail_states"] = {
        tv: {"state": "playing", "attributes": {"supported_features": 256}},
    }
    url = f"{ROOT}/{tv}/power"
    assert client.post(url, json={"state": "off"}, headers=ORIGIN).status_code == 403
    assert home["commands"] == []

    config["devices"][-1]["power_control"] = True
    config_path.write_text(json.dumps(config))
    observed = client.get(ROOT).json()[-1]["television"]["power"]
    assert observed == {"state": "on", "can_turn_on": False, "can_turn_off": True}

    off = client.post(url, json={"state": "off"}, headers=ORIGIN)
    assert off.status_code == 200 and off.json()["confirmed"]
    assert home["commands"] == [("/api/services/media_player/turn_off", {"entity_id": tv})]
    assert client.post(url, json={"state": "on"}, headers=ORIGIN).status_code == 422
    assert len(home["commands"]) == 1

    home["detail_states"][tv]["attributes"]["supported_features"] = 384
    on = client.post(url, json={"state": "on"}, headers=ORIGIN)
    assert on.status_code == 200 and on.json()["confirmed"]
    assert home["commands"][-1] == ("/api/services/media_player/turn_on", {"entity_id": tv})


@pytest.mark.parametrize(("link", "video"), [
    ("https://youtu.be/qJi_J_xg-Ro?t=5", "qJi_J_xg-Ro"),
    ("https://music.youtube.com/watch?v=qJi_J_xg-Ro", "qJi_J_xg-Ro"),
    ("https://www.youtube.com/watch?v=qJi_J_xg-Ro&list=PL123", "qJi_J_xg-Ro"),
    ("https://www.youtube.com/playlist?list=PL123", None),
    ("https://www.youtube.com.evil.example/watch?v=qJi_J_xg-Ro", None),
    ("https://user@www.youtube.com/watch?v=qJi_J_xg-Ro", None),
    ("https://youtu.be/qJi_J_xg-Ro/other", None),
    ("file://youtu.be/qJi_J_xg-Ro", None),
    ("https://[bad", None),
])
def test_youtube_link_parser_accepts_only_video_links(link, video):
    if video is not None:
        assert smart_home.youtube_video_id(link) == video
    else:
        with pytest.raises(smart_home.HTTPException) as rejected:
            smart_home.youtube_video_id(link)
        assert rejected.value.status_code == 422
        assert rejected.value.detail == "invalid_youtube_link"


AUTOMATIONS = "/api/v1/smart-home/automations"


def _automation_config(*, xiaomi: bool = False, timer: bool = False):
    path = smart_home.CONFIG_DIR / "smart-home.json"
    config = json.loads(path.read_text())
    config["scenes"] = {"_desk": {"name": "Biurko", "lights": {LIGHT: {"state": "on"}}}}
    purifier = config["devices"][2]["purifier"]
    purifier["automation"] = {"rpm": "sensor.purifier_rpm", "favorite_level": "number.level"}
    if xiaomi:
        purifier["automation"].update(
            allow_supervised=True, allow_venom_timer=timer,
            lan={"host": "192.168.10.20", "xiaomi_id": 41, "token_file": "purifier.token"},
        )
    path.write_text(json.dumps(config))


def test_manual_purifier_speed_reads_and_writes_the_configured_level(smart_home_client):
    client, home = smart_home_client
    _automation_config()
    home["detail_states"] = {
        "number.level": {"state": "5.0"},
        "sensor.purifier_rpm": {"state": "948"},
    }

    def speed():
        return client.get(ROOT).json()[2]["purifier"]["speed"]

    assert speed() == {"level": 5, "min": 0, "max": 14, "rpm": 948}
    url = f"{ROOT}/switch.purifier/purifier-level"
    result = client.post(url, headers=ORIGIN, json={"level": 0})
    assert result.status_code == 200 and result.json()["confirmed"] is True
    assert result.json()["device"]["purifier"]["speed"]["level"] == 0
    assert home["commands"] == [
        ("/api/services/number/set_value", {"entity_id": "number.level", "value": 0}),
    ]

    home["detail_states"]["number.level"]["state"] = "unavailable"
    home["detail_states"]["sensor.purifier_rpm"]["state"] = "-1"
    assert speed() == {"level": None, "min": 0, "max": 14, "rpm": None}
    home["detail_states"]["number.level"]["state"] = "15"
    assert speed()["level"] is None


def test_manual_purifier_speed_rejects_unsupported_controls_and_modes(smart_home_client):
    client, home = smart_home_client
    url = f"{ROOT}/switch.purifier/purifier-level"

    def post(level):
        return client.post(url, headers=ORIGIN, json={"level": level})

    assert post(5).json()["detail"] == "purifier_level_unsupported"
    _automation_config()
    for level in (-1, 15, "5", True, 5.5):
        assert post(level).status_code == 422
    for mode in ("Auto", "Sleep", "unavailable"):
        home["mode"] = mode
        assert post(5).json()["detail"] == "purifier_not_in_manual"
    home["mode"] = "Manual"
    home["detail_states"] = {"switch.purifier": {"state": "off"}}
    assert post(5).status_code == 409
    forbidden = client.post(f"{ROOT}/{LIGHT}/purifier-level", headers=ORIGIN, json={"level": 5})
    assert forbidden.status_code == 403
    assert not home["commands"]


def _rule(*, purifier: bool = False):
    trigger = {"type": "state_change", "device_id": LIGHT, "capability": "power", "to": "on"}
    action = {"type": "scene", "scene_id": "_desk"}
    if purifier:
        trigger = {"type": "rpm_fall", "device_id": "switch.purifier", "high": 1500, "low": 550}
        action = {"type": "purifier_boost", "device_id": "switch.purifier", "duration_seconds": 60}
    return {"id": "test-rule", "name": "Moja reguła", "trigger": trigger, "action": action}


def test_automation_crud_simulation_and_access(smart_home_client):
    client, home = smart_home_client
    _automation_config()
    assert client.get(AUTOMATIONS).json() == []
    assert not (smart_home.CONFIG_DIR / "home.db").exists()
    capabilities = client.get(f"{AUTOMATIONS}/capabilities").json()
    assert capabilities["scenes"] == [{"id": "_desk", "name": "Biurko"}]
    assert "purifier.rpm" in capabilities["devices"][1]["capabilities"]
    url = f"{AUTOMATIONS}/test-rule"
    rule = _rule()
    assert client.post(AUTOMATIONS, json=rule).status_code == 403
    bad_source = {**rule["trigger"], "device_id": "light.other"}
    assert client.post(
        AUTOMATIONS, headers=ORIGIN, json={**rule, "trigger": bad_source},
    ).json()["detail"] == "unsupported_automation_source"
    assert client.post(
        AUTOMATIONS, headers=ORIGIN, json={**rule, "enabled": True},
    ).json()["detail"] == "automation_must_start_disabled"
    created = client.post(AUTOMATIONS, headers=ORIGIN, json=rule)
    assert created.status_code == 201
    assert client.post(AUTOMATIONS, headers=ORIGIN, json=rule).status_code == 409
    assert client.get(AUTOMATIONS).json() == [created.json()]
    now = datetime.now(timezone.utc) - timedelta(days=1)
    historical = [
        {"device_id": LIGHT, "capability": "power", "value": state,
         "observed_at": (now + timedelta(seconds=index)).isoformat(), "source": "fixture"}
        for index, state in enumerate(("off", "on"))
    ]
    decision = client.post(
        f"{url}/simulate", headers=ORIGIN, json={"observations": historical},
    ).json()["decision"]
    assert decision["triggered"] and decision["source"] == "fixture"
    assert client.post(f"{url}/simulate", headers=ORIGIN).json()["decision"]["reason"] == "baseline"
    updated = {**created.json(), "enabled": True}
    assert client.put(url, headers=ORIGIN, json=updated).json()["revision"] == 2
    assert client.put(url, headers=ORIGIN, json=updated).status_code == 409
    assert client.get(f"{url}/runs").json() == []
    assert client.delete(url, params={"revision": 2}).status_code == 403
    assert client.delete(url, headers=ORIGIN, params={"revision": 1}).status_code == 409
    assert client.delete(url, headers=ORIGIN, params={"revision": 2}).status_code == 204
    assert client.post(f"{url}/simulate", headers=ORIGIN).status_code == 404
    assert home["commands"] == []


def test_purifier_uses_lan_for_supervision_and_handles_stale_ha(smart_home_client, monkeypatch):
    client, home = smart_home_client
    _automation_config()
    stamp = datetime.now(timezone.utc) - timedelta(minutes=5)
    home["mode"] = "Auto"
    home["detail_states"] = {
        "sensor.purifier_rpm": {"state": "944", "last_updated": stamp.isoformat()},
    }
    rule = client.post(AUTOMATIONS, headers=ORIGIN, json=_rule(purifier=True)).json()
    url = f"{AUTOMATIONS}/test-rule"
    decision = client.post(f"{url}/simulate", headers=ORIGIN).json()["decision"]
    assert decision["reason"] == "stale_observation"
    assert decision["source"] == "home_assistant"
    assert decision["age_seconds"] >= 299
    assert client.put(
        url, headers=ORIGIN, json={**rule, "enabled": True},
    ).json()["detail"] == "purifier_unattended_not_verified"
    assert client.post(
        f"{url}/supervise", headers=ORIGIN,
    ).json()["detail"] == "automation_supervision_unsupported"
    _automation_config(xiaomi=True)

    async def read_xiaomi(config, directory):
        assert config.xiaomi_id == 41 and directory == smart_home.CONFIG_DIR
        return PurifierState(power=True, mode="auto", level=5, rpm=400)

    monkeypatch.setattr(automation_gateway, "read_xiaomi", read_xiaomi)
    assert client.post(
        f"{url}/simulate", headers=ORIGIN,
    ).json()["observations"][0]["value"] == 400
    assert client.post(
        f"{url}/supervise", headers=ORIGIN,
    ).json()["detail"] == "automation_runner_unavailable"

    class Engine:
        async def stop_rule(self, rule_id):
            assert rule_id == "test-rule"

    monkeypatch.setattr(automation_runtime.runtime, "engine", Engine())
    expires = client.post(f"{url}/supervise", headers=ORIGIN).json()["expires_at"]
    assert expires and client.get(f"{url}/supervise").json()["expires_at"] == expires
    assert client.post(f"{url}/supervise", headers=ORIGIN).status_code == 409
    assert client.delete(f"{url}/supervise", headers=ORIGIN).status_code == 204
    assert client.get(f"{url}/supervise").json()["expires_at"] is None
    assert home["commands"] == []


def test_venom_timer_can_be_enabled_with_verified_lan(smart_home_client, monkeypatch):
    client, _ = smart_home_client
    _automation_config(xiaomi=True, timer=True)
    rule = client.post(AUTOMATIONS, headers=ORIGIN, json=_rule(purifier=True)).json()
    url = f"{AUTOMATIONS}/test-rule"
    candidate = {**rule, "enabled": True}
    devices = client.get(f"{AUTOMATIONS}/capabilities").json()["devices"]
    purifier = next(device for device in devices if device["id"] == "switch.purifier")
    assert purifier["boost_venom_timer"] and not purifier["boost_guaranteed"]

    async def offline(config, directory):
        raise automation_gateway.LanUnavailable("offline")

    monkeypatch.setattr(automation_gateway, "read_xiaomi", offline)
    rejected = client.put(url, headers=ORIGIN, json=candidate)
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "purifier_lan_unavailable"
    assert client.get(AUTOMATIONS).json() == [rule]

    async def online(config, directory):
        return PurifierState(power=True, mode="auto", level=5, rpm=400)

    monkeypatch.setattr(automation_gateway, "read_xiaomi", online)
    accepted = client.put(url, headers=ORIGIN, json=candidate)
    assert accepted.status_code == 200
    assert accepted.json()["enabled"]
    assert accepted.json()["revision"] == 2


def test_purifier_automation_writes_to_the_configured_ha_entities(smart_home_client):
    _, home = smart_home_client
    _automation_config(xiaomi=True)
    gateway = automation_gateway.DeviceGateway(smart_home.load_device_config())

    async def command():
        await gateway.set_purifier_level("switch.purifier", 14)
        await gateway.set_purifier_mode("switch.purifier", "auto")

    run(command())
    assert home["commands"] == [
        ("/api/services/number/set_value", {"entity_id": "number.level", "value": 14}),
        ("/api/services/select/select_option", {"entity_id": "select.purifier", "option": "Auto"}),
    ]


def test_backend_executes_scene_with_no_browser_request(smart_home_client, monkeypatch):
    client, home = smart_home_client
    _automation_config()
    created = client.post(AUTOMATIONS, headers=ORIGIN, json=_rule()).json()
    url = f"{AUTOMATIONS}/test-rule"
    assert client.put(url, headers=ORIGIN, json={**created, "enabled": True}).status_code == 200
    runner = automation_runtime.AutomationRuntime()
    monkeypatch.setattr(automation_runtime, "_SCAN_SECONDS", 0.01)

    count = 0

    async def sample(self, device_id, capability):
        nonlocal count
        count += 1
        return Observation(
            device_id=device_id, capability=capability, value="off" if count == 1 else "on",
            source="fixture", observed_at=datetime.now(timezone.utc),
        )

    monkeypatch.setattr(automation_gateway.DeviceGateway, "sample", sample)

    async def execute_without_requests():
        task = asyncio.create_task(runner.run())
        try:
            async with asyncio.timeout(4):
                while not home["commands"]:
                    await asyncio.sleep(0.01)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    run(execute_without_requests())
    assert home["commands"] == [
        ("/api/services/scene/apply", {"entities": {LIGHT: {"state": "on"}}}),
    ]
    assert client.get(f"{url}/runs").json()[0]["source"] == "fixture"


def test_shared_scheduler_wakes_at_saved_deadline_before_scan(smart_home_client, monkeypatch):
    client, _ = smart_home_client
    _automation_config(xiaomi=True, timer=True)
    state = PurifierState(power=True, mode="auto", level=5, rpm=400)
    samples = []

    async def read_lan(*_):
        return state

    async def set_mode(_, device_id, mode):
        nonlocal state
        state = state.model_copy(update={"mode": mode})

    async def set_level(_, device_id, level):
        nonlocal state
        state = state.model_copy(update={"level": level})

    original_sample = automation_gateway.DeviceGateway.sample

    async def sample(self, device_id, capability):
        samples.append(device_id)
        return await original_sample(self, device_id, capability)

    monkeypatch.setattr(automation_gateway, "read_xiaomi", read_lan)
    monkeypatch.setattr(automation_gateway.DeviceGateway, "sample", sample)
    monkeypatch.setattr(automation_gateway.DeviceGateway, "set_purifier_mode", set_mode)
    monkeypatch.setattr(automation_gateway.DeviceGateway, "set_purifier_level", set_level)
    monkeypatch.setattr(automation_runtime, "_SCAN_SECONDS", 20)
    rule = client.post(AUTOMATIONS, headers=ORIGIN, json=_rule(purifier=True)).json()
    response = client.put(
        f"{AUTOMATIONS}/{rule['id']}", headers=ORIGIN, json={**rule, "enabled": True},
    )
    assert response.status_code == 200
    rule = response.json()

    async def check():
        nonlocal state
        store = AutomationStore(automation_runtime.database_path())
        state = state.model_copy(update={"mode": "manual", "level": 14})
        now = datetime.now(timezone.utc)
        record = RunRecord(
            id="persisted-timer", rule_id=rule["id"], revision=rule["revision"],
            trigger_key="prior", device_id=rule["action"]["device_id"], started_at=now,
            updated_at=now, original_level=5, boost_level=14, reason="rpm_fell",
        )
        assert await store.reserve(record)
        deadline = now + timedelta(milliseconds=250)
        await store.save(record.model_copy(update={
            "status": "boosting", "deadline": deadline, "confirmed_at": now, "confirmed": True,
        }))
        runner = automation_runtime.AutomationRuntime()
        task = asyncio.create_task(runner.run())
        try:
            async with asyncio.timeout(3):
                while not store.list_runs(rule_id=rule["id"])[0].restored:
                    await asyncio.sleep(0.01)
            result = store.list_runs(rule_id=rule["id"])[0]
            assert result.status == "succeeded"
            assert result.updated_at >= deadline
            assert state.mode == "auto" and state.level == 5
            assert samples == [record.device_id]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    run(check())


def test_execution_stream_reads_saved_deadline_and_pushes_committed_states(smart_home_client):
    client, _ = smart_home_client
    _automation_config()
    created = client.post(AUTOMATIONS, headers=ORIGIN, json=_rule(purifier=True))
    assert created.status_code == 201
    rule = created.json()

    async def check():
        store = automation_runtime.runtime.execution_store(automation_runtime.database_path())
        response = await automations.stream_executions()
        assert response.media_type == "text/event-stream"
        now = datetime.now(timezone.utc)
        record = RunRecord(
            id="run-timer", rule_id=rule["id"], revision=rule["revision"], trigger_key="cycle-1",
            started_at=now, updated_at=now, reason="rpm_fell",
        )

        async def next_snapshot(events):
            async with asyncio.timeout(2):
                frame = await anext(events)
            assert frame.startswith("data: ") and frame.endswith("\n\n")
            return automations.ExecutionSnapshot.model_validate_json(frame[6:])

        events = response.body_iterator
        try:
            assert (await next_snapshot(events)).runs == []
            push = asyncio.create_task(next_snapshot(events))
            done, _ = await asyncio.wait([push], timeout=0.025)
            assert not done
            assert await store.reserve(record)
            assert (await push).runs[0].status == "pending"

            provisional = now + timedelta(seconds=30)
            await store.save(record.model_copy(update={
                "status": "applying", "deadline": provisional,
            }))
            assert (await next_snapshot(events)).runs[0].deadline is None

            deadline = now + timedelta(seconds=60)
            boosting = record.model_copy(update={
                "status": "boosting", "deadline": deadline, "confirmed": True,
            })
            await store.save(boosting)
            snapshot = await next_snapshot(events)
            assert snapshot.server_time >= now
            assert snapshot.runs[0].deadline == deadline

            reconnect = automations.execution_events()
            try:
                assert (await next_snapshot(reconnect)).runs == snapshot.runs
            finally:
                await reconnect.aclose()

            await store.save(boosting.model_copy(update={
                "status": "restoring", "error": "restore_unavailable",
            }))
            restoring = (await next_snapshot(events)).runs[0]
            assert restoring.status == "restoring" and restoring.confirmation_delayed
            assert restoring.deadline == deadline

            await store.save(boosting.model_copy(update={"status": "succeeded", "restored": True}))
            completed = (await next_snapshot(events)).runs[0]
            assert completed.status == "succeeded" and completed.restored is True
        finally:
            await events.aclose()

        store.update(rule["id"], rule["revision"], {})
        assert store.current_runs() == []

    run(check())


def test_map_route_only_for_configured_robot(smart_home_client, monkeypatch):
    from venom_module_smart_home.xiaomi import maps
    from venom_module_smart_home.xiaomi.session import LoginRequired

    client, home = smart_home_client
    entity = "vacuum.xiaomi_de_123_ov51gl"
    path = smart_home.CONFIG_DIR / "smart-home.json"
    assert client.get(f"{ROOT}/{entity}/map").status_code == 404
    assert client.get(f"{ROOT}/{LIGHT}/map").status_code == 404
    path.write_text(path.read_text().replace(VACUUM, entity))
    url = f"{ROOT}/{entity}/map"
    assert client.get(url).status_code == 503
    ref = '{"obj_name":"42/123/0"}'
    home["detail_states"] = {"sensor.xiaomi_de_123_ov51gl_map_obj_name_p_10_1": {"state": ref}}
    calls = []

    def read(device, state):
        calls.append((device, state))
        if len(calls) == 2:
            raise LoginRequired
        if len(calls) == 3:
            raise ValueError("private-url")
        return {"rooms": []}

    monkeypatch.setattr(maps, "read_map", read)
    res = client.get(url)
    assert res.json() == {"rooms": []}
    assert "no-store" in res.headers["cache-control"]
    assert calls == [(entity, ref)]
    assert client.get(url).status_code == 409
    assert client.get(url).json() == {"detail": "map_fetch_failed"}
    assert not home["commands"]


def test_spatial_map_route_reuses_configured_read_and_does_not_expose_upstream_metadata(
    smart_home_client, monkeypatch
):
    import base64
    import zlib

    from venom_module_smart_home.xiaomi import maps
    from venom_module_smart_home.xiaomi.session import LoginRequired

    client, home = smart_home_client
    entity = "vacuum.xiaomi_de_123_ov51gl"
    url = f"{ROOT}/{entity}/map/spatial"
    path = smart_home.CONFIG_DIR / "smart-home.json"
    assert client.get(url).status_code == 404
    assert client.get(f"{ROOT}/{LIGHT}/map/spatial").status_code == 404
    path.write_text(path.read_text().replace(VACUUM, entity))
    assert client.get(url).status_code == 503
    ref = '{"obj_name":"42/123/0"}'
    home["detail_states"] = {"sensor.xiaomi_de_123_ov51gl_map_obj_name_p_10_1": {"state": ref}}
    calls = []

    def fetch(device, state):
        calls.append((device, state))
        if len(calls) == 2:
            raise LoginRequired
        if len(calls) == 3:
            raise ValueError("private-url")
        return {
            "width": 1,
            "height": 2,
            "resolution": 50,
            "origin_x": -25,
            "origin_y": 0,
            "map_data": base64.b64encode(zlib.compress(bytes([0, 4]))).decode(),
        }

    monkeypatch.setattr(maps, "fetch", fetch)
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    document = response.json()
    assert document["schema_version"] == 1 and document["status"] == "pending"
    assert document["layers"][0]["metadata"]["native_origin"] == [-25, 0]
    assert document["layers"][0]["cells"] == [-1, -1]
    assert document["created_ms"] > 0
    assert ref not in response.text
    assert calls == [(entity, ref)]
    assert client.get(url).status_code == 409
    assert client.get(url).json() == {"detail": "map_fetch_failed"}
    assert not home["commands"]
