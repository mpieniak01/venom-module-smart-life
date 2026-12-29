import base64
import hashlib
import json
import math
import time
import zlib
from urllib.parse import urlparse

import requests

from ..vacuum_map import H40_ENTITY
from .decoder import decrypt_xiaomi_json_map
from .session import LoginRequired, restore, save

_SPATIAL_MAX_VERTICES = 250_000
_SPATIAL_MAX_METADATA_BYTES = 64 * 1024
_SPATIAL_MAX_TIMESTAMP_MS = 2**53 - 1


def fetch(entity: str, state: str) -> dict:
    match = H40_ENTITY.fullmatch(entity)
    if not match:
        raise ValueError
    server, did = match.groups()
    ref = json.loads(state)["obj_name"]
    cloud = restore()
    try:
        if not str(cloud.user_id).isdigit() or ref != f"{cloud.user_id}/{did}/0":
            raise LoginRequired
        for attempt in range(2):
            url = cloud.map_url(server, did, endpoint="get_interim_file_url", obj_name=ref)
            if url:
                break
            if attempt:
                raise ValueError("Map unavailable after session renewal")
            if not cloud.refresh():
                raise LoginRequired
            save(cloud, renewal=True)
        parsed = urlparse(url)
        if parsed.scheme != "https" or not (parsed.hostname or "").endswith(
            (".mi.com", ".xiaomi.net", ".mi-img.com", ".xiaomi.com", ".mi-fds.com")
        ):
            raise ValueError
        with requests.get(url, timeout=12, allow_redirects=False, stream=True) as response:
            if response.status_code != 200:
                raise ValueError
            raw = response.raw.read(4194305)
            if len(raw) > 4194304:
                raise ValueError
        return json.loads(decrypt_xiaomi_json_map(raw, "xiaomi.vacuum.ov51gl", did))
    finally:
        cloud._s.close()


def snapshot(data: dict, *, strict_grid: bool = False) -> dict:
    width, height, step = data["width"], data["height"], data["resolution"]
    if not all(type(v) is int and 0 < v <= 2048 for v in (width, height, step)):
        raise ValueError
    stream = zlib.decompressobj()
    grid = stream.decompress(base64.b64decode(data["map_data"], validate=True), width * height + 1)
    if not stream.eof or len(grid) != width * height or (strict_grid and stream.unused_data):
        raise ValueError

    def point(item, prefix=""):
        x = (item[prefix + "x"] - data["origin_x"]) / step
        y = (item[prefix + "y"] - data["origin_y"]) / step
        if not (0 <= x < width and 0 <= y < height):
            return None
        x, y = round(x, 2), round(y, 2)
        if strict_grid and not (0 <= x < width and 0 <= y < height):
            return None
        return [x, y]

    rooms = []
    attrs = {item["id"]: item for item in data.get("room_attrs", [])}
    for room in data.get("map_room_info", []):
        key = room["grid_id"]
        if type(key) is not int or not 3 <= key <= 63:
            continue
        item = attrs.get(room["room_id"], {})
        rooms.append(
            {
                "id": key,
                "name": str(item.get("room_name") or key)[:64],
                "center": point(item, "name_pos_") if "name_pos_x" in item else None,
            }
        )
    segments = []
    line = []
    points = (data.get("paths") or {}).get("points") or []
    if isinstance(points, str):
        points = json.loads(points)
    for p in points:
        xy = point(p) if p["x"] or p["y"] else None
        if not xy or p.get("type") == 0:
            if line:
                segments.append(line)
            line = []
        if xy:
            line.append(xy)
    if line:
        segments.append(line)
    return {
        "width": width,
        "height": height,
        "step": step,
        "grid": base64.b64encode(grid).decode("ascii"),
        "rooms": rooms,
        "route": segments,
        "robot": point(data["position"]) if data.get("position") else None,
        "dock": point(data, "pile_") if data.get("have_pile") else None,
    }


def read_map(entity: str, state: str) -> dict:
    return snapshot(fetch(entity, state))


def spatial_snapshot(entity: str, data: dict, *, created_ms: int) -> dict:
    """Export H40 source coordinates for the versioned Spatial Memory catalog."""
    if not H40_ENTITY.fullmatch(entity):
        raise ValueError("Unsupported map source")
    if type(created_ms) is not int or not 0 <= created_ms <= _SPATIAL_MAX_TIMESTAMP_MS:
        raise ValueError("Invalid map timestamp")
    plan = snapshot(data, strict_grid=True)
    source_id = "h40-" + hashlib.sha256(entity.encode()).hexdigest()[:16]
    native_map_id = data.get("map_id")
    if type(native_map_id) is int or (
        isinstance(native_map_id, str) and 0 < len(native_map_id) <= 128
    ):
        map_key = hashlib.sha256(str(native_map_id).encode()).hexdigest()[:16]
        identity = "payload_map_id"
    else:
        # A transient Xiaomi object slot does not identify a persistent room or floor.
        map_key = "current"
        identity = "unverified_current_slot"
    map_id = f"{source_id}-{map_key}"
    frame_id = f"{map_id}-grid"
    native_origin = [data.get("origin_x"), data.get("origin_y")]
    if not all(type(v) in (int, float) and math.isfinite(v) for v in native_origin):
        native_origin = None

    room_ids = {
        room["grid_id"]: room["room_id"]
        for room in data.get("map_room_info", [])
        if type(room["grid_id"]) is int and 3 <= room["grid_id"] <= 63
    }
    rooms = []
    room_codes = set()
    room_keys = set()
    for room in plan["rooms"]:
        code = room["id"]
        if code in room_codes:
            raise ValueError("Duplicate room grid code")
        room_codes.add(code)
        native_id = room_ids[code]
        # A vendor room identifier can be stable across revisions; fall back to a grid code.
        if type(native_id) is int or (isinstance(native_id, str) and 0 < len(native_id) <= 64):
            room_key = hashlib.sha256(str(native_id).encode()).hexdigest()[:16]
            room_id = f"{map_id}-room-{room_key}"
        else:
            room_id = f"{map_id}-room-grid-{code}"
        if room_id in room_keys:
            raise ValueError("Duplicate room identifier")
        room_keys.add(room_id)
        # Reject malformed Unicode before the HTTP response or catalog import
        # attempts to encode the private room metadata as UTF-8.
        room["name"].encode("utf-8")
        rooms.append({
            "id": room_id,
            "grid_id": code,
            "name": room["name"],
            "center": room["center"],
        })

    raw_codes = set(base64.b64decode(plan["grid"], validate=True))
    common = {"source_id": source_id, "frame_id": frame_id, "status": "pending"}
    layers = [{
        **common,
        "layer_id": "grid",
        "kind": "grid",
        "width": plan["width"],
        "height": plan["height"],
        "origin": [0, 0],
        "step": 1,
        # Raw cell codes and room IDs are known; their occupancy semantics are unqualified.
        "cells": [-1] * (plan["width"] * plan["height"]),
        "raw_cells_base64": plan["grid"],
        "legend": {
            str(code): f"room:{code}" if code in room_codes else "unknown"
            for code in sorted(raw_codes)
        },
        "metadata": {
            "adapter": "xiaomi.h40",
            "map_identity": identity,
            "native_origin": native_origin,
            "native_resolution": plan["step"],
            "native_unit": "unknown",
            "rooms": rooms,
        },
    }]

    def add_points(kind: str, points: list, metadata: dict | None = None):
        if points:
            layers.append({
                **common,
                "layer_id": kind,
                "kind": "points",
                "semantic": kind,
                "vertices": [[x, y, 0] for x, y in points],
                "metadata": metadata or {},
            })

    centered_rooms = [room for room in rooms if room["center"] is not None]
    add_points(
        "room_centers",
        [room["center"] for room in centered_rooms],
        {"room_ids": [room["id"] for room in centered_rooms]},
    )
    for name in ("robot", "dock"):
        if plan[name] is not None:
            add_points(name, [plan[name]])
    route_lengths = [len(segment) for segment in plan["route"]]
    route_count = sum(route_lengths)
    route_metadata = {"segment_lengths": route_lengths}
    if route_count > _SPATIAL_MAX_VERTICES or len(
        json.dumps(route_metadata, separators=(",", ":")).encode()
    ) > _SPATIAL_MAX_METADATA_BYTES:
        # Preserve the static map if the optional trajectory exceeds interchange limits.
        layers[0]["metadata"]["route_status"] = "exceeds_contract_limits"
        layers[0]["metadata"]["route_point_count"] = route_count
    else:
        add_points(
            "route",
            [point for segment in plan["route"] for point in segment],
            route_metadata,
        )

    document = {
        "schema_version": 1,
        "map_id": map_id,
        "frame": {
            "id": frame_id,
            "unit": "cell",
            "handedness": "unknown",
            "axes": ["column", "row", "plane_normal"],
        },
        "status": "pending",
        "previous_revision": None,
        "layers": layers,
    }
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)
    revision = hashlib.sha256(canonical.encode()).hexdigest()
    for layer in layers:
        layer["source_revision"] = revision
    document.update({
        "revision": revision,
        "created_ms": created_ms,
        "sources": [{
            "source_id": source_id,
            "revision": revision,
            "session_id": None,
            "captured_ms": None,
        }],
    })
    return document


def read_spatial_map(entity: str, state: str) -> dict:
    data = fetch(entity, state)
    return spatial_snapshot(entity, data, created_ms=time.time_ns() // 1_000_000)
