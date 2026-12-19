import base64
import json
import zlib
from urllib.parse import urlparse

import requests

from ..vacuum_map import H40_ENTITY
from .decoder import decrypt_xiaomi_json_map
from .session import LoginRequired, restore, save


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


def snapshot(data: dict) -> dict:
    width, height, step = data["width"], data["height"], data["resolution"]
    if not all(type(v) is int and 0 < v <= 2048 for v in (width, height, step)):
        raise ValueError
    stream = zlib.decompressobj()
    grid = stream.decompress(base64.b64decode(data["map_data"], validate=True), width * height + 1)
    if not stream.eof or len(grid) != width * height:
        raise ValueError

    def point(item, prefix=""):
        x = (item[prefix + "x"] - data["origin_x"]) / step
        y = (item[prefix + "y"] - data["origin_y"]) / step
        if not (0 <= x < width and 0 <= y < height):
            return None
        return [round(x, 2), round(y, 2)]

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
