from __future__ import annotations

import json
from pathlib import Path


def test_manifest_contract() -> None:
    manifest_path = Path(__file__).resolve().parents[1] / "module.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert payload["module_id"] == "smart_home"
    assert payload["backend"]["router_import"] == "venom_module_smart_home.api.smart_home:router"
    assert payload["frontend"]["nav_path"] == "/smart-life"

    policy = payload["backend"]["data_policy"]
    assert policy["storage_mode"] == "core_prefixed"
    assert policy["mutation_guard"] == "core_environment_policy"
    assert policy["state_files"] == [
        "activity.sqlite3", "weather.sqlite3", "home.sqlite3", "home.runner.sqlite3",
        "home.commands.sqlite3", "de440s.bsp", "smart_tv.sqlite3",
    ]
