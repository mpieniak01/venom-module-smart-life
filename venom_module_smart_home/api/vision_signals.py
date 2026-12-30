"""Read the optional in-process Vision provider without starting one or opening cameras."""

import sys
from datetime import datetime, timezone

from fastapi import HTTPException

from ..automation_models import Observation, StateChange


def _provider():
    return sys.modules.get("venom_module_vision.live")


def sources() -> dict[str, str]:
    provider = _provider()
    return provider.automation_sources() if provider else {}


def signals(device_id: str) -> list[str]:
    return list(_provider().SIGNALS) if device_id in sources() else []


def labels() -> dict[str, dict[str, str]]:
    provider = _provider()
    get_labels = getattr(provider, "signal_labels", None)
    return get_labels() if get_labels and sources() else {}


def sample(device_id: str, capability: str) -> Observation:
    provider = _provider()
    row = provider.reading(device_id, capability) if capability in signals(device_id) else None
    return Observation(
        device_id=device_id,
        capability=capability,
        source="vision",
        observed_at=row[1] if row else datetime.now(timezone.utc),
        available=row is not None,
        value=row[0] if row else None,
    )


def validate_trigger(trigger: StateChange) -> None:
    for value in (trigger.to, trigger.from_value):
        if value is None:
            continue
        if trigger.capability == "vision.objects":
            valid = type(value) is int and 0 <= value <= 64
        else:
            valid = isinstance(value, bool)
        if not valid:
            raise HTTPException(422, detail="invalid_vision_signal_type")
