"""Public metadata only. Xiaomi object identifiers stay on the server."""

import json
import re

from pydantic import BaseModel

H40_ENTITY = re.compile(r"vacuum\.xiaomi_(de|us|cn|ru|sg|tw|in|i2)_([0-9]+)_ov51gl")


class MapSummary(BaseModel):
    active: str | None
    rooms: list[str] | None
    backups: int | None
    map_reference: bool
    route_reference: bool


def map_sensors(entity: str) -> list[str]:
    if not H40_ENTITY.fullmatch(entity):
        return []
    return [
        f"sensor.{entity.split('.')[1]}_{suffix}"
        for suffix in (
            "map_management_p_10_5",
            "room_information_p_2_16",
            "backup_map_list_p_10_13",
            "map_obj_name_p_10_1",
            "trajectory_obj_name_p_10_2",
        )
    ]


def _object(raw: str) -> dict:
    try:
        value = json.loads(raw)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _reference(data: dict) -> bool:
    name = data.get("obj_name")
    return isinstance(name, str) and bool(re.fullmatch(r"[0-9]+/[0-9]+/[0-9]+", name))


def _names(data: dict, current: dict) -> list[str] | None:
    rooms = data.get("rooms")
    # H40 map_uid identifies the stored object slot, not the map_id.
    uid = data.get("map_uid")
    if (
        not isinstance(rooms, list)
        or type(uid) is not int
        or not _reference(current)
        or current["obj_name"].rsplit("/", 1)[1] != str(uid)
    ):
        return None
    names = {}
    for room in rooms:
        if not isinstance(room, dict) or type(room.get("id")) is not int:
            return None
        name = room.get("name")
        if not isinstance(name, str) or not name.strip():
            return None
        names[room["id"]] = name.strip()
    return list(names.values())


def summarize(states: list[str]) -> MapSummary:
    maps, rooms, backups, plan, route = map(_object, states)
    entries = maps.get("map_array")
    active = (
        [item for item in entries if isinstance(item, dict) and item.get("is_current") is True]
        if isinstance(entries, list)
        else []
    )
    current = active[0] if len(active) == 1 else {}
    name = current.get("map_name")
    copies = backups.get("backup_map_arr")
    count = None
    if isinstance(copies, list) and all(
        isinstance(c, dict) and type(c.get("backup_id")) is int for c in copies
    ):
        count = len({c["backup_id"] for c in copies})
    return MapSummary(
        active=name.strip() if isinstance(name, str) and name.strip() else None,
        rooms=_names(rooms, current) if current else None,
        backups=count,
        map_reference=_reference(plan),
        route_reference=_reference(route) and route.get("obj_name") != plan.get("obj_name"),
    )
