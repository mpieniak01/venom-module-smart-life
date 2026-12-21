import asyncio
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response

from venom_module_smart_home.api import automations, smart_home, vision_signals
from venom_module_smart_home.api.automation_gateway import DeviceGateway
from venom_module_smart_home.automation_engine import evaluate
from venom_module_smart_home.automation_models import AutomationRule, RuleMemory


def test_optional_vision_provider(monkeypatch):
    monkeypatch.delitem(sys.modules, "venom_module_vision.live", raising=False)
    assert vision_signals.sources() == {}
    assert not vision_signals.sample("vision.usb", "vision.motion").available
    config = SimpleNamespace(devices=[])
    monkeypatch.setattr(smart_home, "load_device_config", lambda: config)
    monkeypatch.setattr(
        smart_home,
        "configured_scenes",
        lambda _: [(SimpleNamespace(id="scene"), SimpleNamespace(name="Scene"))],
    )
    rule = AutomationRule(
        id="person",
        name="Person",
        enabled=True,
        trigger={
            "type": "state_change",
            "device_id": "vision.usb",
            "capability": "vision.person",
            "to": True,
        },
        action={"type": "scene", "scene_id": "scene"},
    )
    with pytest.raises(HTTPException):
        automations.validate_rule(rule)

    rows = iter([False, True, None])

    def reading(*args):
        value = next(rows)
        return (value, datetime.now(timezone.utc)) if value is not None else None

    monkeypatch.setitem(
        sys.modules,
        "venom_module_vision.live",
        SimpleNamespace(
            automation_sources=lambda: {"vision.usb": "USB"},
            SIGNALS=["vision.person"],
            reading=reading,
        ),
    )
    automations.validate_rule(rule)
    devices = asyncio.run(automations.capabilities(Response())).devices
    assert devices[0].capabilities == ["vision.person"]
    gateway = DeviceGateway(config)
    memory = RuleMemory()
    for expected in [False, True, False]:
        obs = asyncio.run(gateway.sample("vision.usb", "vision.person"))
        decision, memory = evaluate(rule, obs, memory, now=obs.observed_at)
        assert decision.triggered is expected
    assert not obs.available


@pytest.mark.parametrize(
    "signal, value, valid",
    [
        ("chair", True, True),
        ("chair", "true", False),
        ("chair", 1, False),
        ("objects", 0, True),
        ("objects", 64, True),
        ("objects", -1, False),
        ("objects", True, False),
        ("objects", 65, False),
    ],
)
def test_vision_trigger_types(signal, value, valid):
    for field in ("to", "from_value"):
        args = {"to": 2 if signal == "objects" else False, field: value}
        trigger = vision_signals.StateChange(
            type="state_change", device_id="vision.usb", capability="vision." + signal, **args
        )
        if valid:
            vision_signals.validate_trigger(trigger)
        else:
            with pytest.raises(HTTPException) as exc:
                vision_signals.validate_trigger(trigger)
            assert exc.value.status_code == 422
