import asyncio
import json

import httpx

from venom_module_smart_home.api.smart_home import DeviceConfig, read_device_info
from venom_module_smart_home.vacuum_map import map_sensors, summarize

ROBOT = "vacuum.xiaomi_de_123_ov51gl"


def test_map_summary_limits_scope_and_uses_object_slot():
    assert not map_sensors("vacuum.other")
    assert not map_sensors("vacuum.xiaomi_zz_123_ov51gl")
    assert map_sensors("vacuum.xiaomi_i2_123_ov51gl")
    assert not map_sensors("light.xiaomi_de_123_ov51gl")
    room = {"id": 4, "name": "A"}
    states = [
        {"map_array": [{"is_current": True, "map_id": 1, "map_name": "X", "obj_name": "1/2/3"}]},
        {"map_uid": 3, "rooms": [room, room]},
        {"backup_map_arr": [{"backup_id": 1}, {"backup_id": 1}]},
        {"obj_name": "1/2/0"},
        {"obj_name": "1/2/1"},
    ]
    info = summarize(list(map(json.dumps, states)))
    assert info.model_dump() == dict(
        active="X", rooms=["A"], backups=1, map_reference=True, route_reference=True
    )
    states[1]["map_uid"] = 1
    states[4] = states[3]
    info = summarize(list(map(json.dumps, states)))
    assert info.rooms is None and not info.route_reference
    states[1] = {"map_uid": 3, "rooms": [None]}
    assert summarize(list(map(json.dumps, states))).rooms is None
    states[1]["rooms"] = [{"id": 4, "name": None}]
    assert summarize(list(map(json.dumps, states))).rooms is None


def test_optional_map_failures_do_not_block_details():
    def respond(request):
        assert request.method == "GET"
        entity = request.url.path.split("/")[-1]
        if entity == ROBOT:
            return httpx.Response(200, json={"state": "docked"})
        assert entity in map_sensors(ROBOT)
        if "room_information" in entity:
            return httpx.Response(500)
        return httpx.Response(200, json={"state": '{"truncated":'})

    async def read():
        async with httpx.AsyncClient(
            base_url="http://localhost/", transport=httpx.MockTransport(respond)
        ) as client:
            return await read_device_info(client, DeviceConfig(entity_id=ROBOT, name="Robot"))

    details = asyncio.run(read())
    assert details.state == "docked"
    assert details.vacuum_map.backups is None
    assert not details.vacuum_map.map_reference


def test_grid_world_coordinates_and_route_segments():
    import base64
    import zlib

    import pytest

    from venom_module_smart_home.xiaomi.maps import snapshot

    grid = bytes([4, 4, 0, 255, 4, 1])
    data = dict(
        width=3,
        height=2,
        resolution=50,
        origin_x=-50,
        origin_y=100,
        map_data=base64.b64encode(zlib.compress(grid)),
        have_pile=True,
        pile_x=-50,
        pile_y=100,
        position=dict(x=50, y=150),
        map_room_info=[dict(grid_id=4, room_id=9)],
        room_attrs=[dict(id=9, room_name="A", name_pos_x=0, name_pos_y=150)],
        paths=dict(
            points=[
                dict(x=-50, y=100, type=0),
                dict(x=0, y=150, type=1),
                dict(x=0, y=0),
                dict(x=50, y=150, type=0),
            ]
        ),
    )
    result = snapshot(data)
    assert base64.b64decode(result["grid"]) == grid
    assert result["rooms"] == [dict(id=4, name="A", center=[1, 1])]
    assert result["route"] == [[[0, 0], [1, 1]], [[2, 1]]]
    assert result["dock"] == [0, 0] and result["robot"] == [2, 1]
    with pytest.raises(ValueError):
        snapshot(dict(data, width=2))
    with pytest.raises(ValueError):
        snapshot(dict(data, resolution=0))


def test_restore_and_renew_session_only_when_needed(tmp_path, monkeypatch):
    import base64
    import zlib
    from unittest.mock import MagicMock

    import pytest

    from venom_module_smart_home.xiaomi import maps, session

    monkeypatch.setattr(session, "ROOT", tmp_path)
    monkeypatch.setattr(session, "SESSION", tmp_path / "session.json")
    with pytest.raises(session.LoginRequired):
        session.restore()
    cloud = session.XiaomiCloud()
    cloud.restore_session("42", "test", "token", "renew")
    session.save(cloud)
    assert session.SESSION.stat().st_mode & 0o777 == 0o600
    assert session.restore().pass_token == "renew"
    with pytest.raises(session.LoginRequired):
        maps.fetch(ROBOT, '{"obj_name":"42/456/0"}')
    calls = iter([None, "https://test.mi.com/map"])
    monkeypatch.setattr(cloud, "map_url", lambda *a, **kw: next(calls))
    monkeypatch.setattr(maps, "restore", lambda: cloud)

    def refresh():
        cloud.service_token = "new"
        return True

    monkeypatch.setattr(cloud, "refresh", refresh)
    response = MagicMock()
    response.__enter__.return_value = response
    response.status_code = 200
    response.raw.read.return_value = base64.b64encode(zlib.compress(b'{"width": 3}'))
    monkeypatch.setattr(maps.requests, "get", lambda *a, **kw: response)
    assert maps.fetch(ROBOT, '{"obj_name":"42/123/0"}') == {"width": 3}
    assert session.restore().service_token == "new"


def test_reject_oversized_and_incomplete_map_payload(monkeypatch):
    import zlib

    import pytest

    from venom_module_smart_home.xiaomi import decoder

    monkeypatch.setattr(decoder, "_MAX_JSON_BYTES", 8)
    assert decoder._decompress(zlib.compress(b"x" * 8)) == b"x" * 8
    for payload in (zlib.compress(b"x" * 9), zlib.compress(b"x")[:-1]):
        with pytest.raises(ValueError):
            decoder._decompress(payload)


def test_renewal_cannot_restore_disconnected_or_replaced_session(tmp_path, monkeypatch):
    import pytest

    from venom_module_smart_home.xiaomi import maps, session

    monkeypatch.setattr(session, "ROOT", tmp_path)
    monkeypatch.setattr(session, "SESSION", tmp_path / "session.json")
    cloud = session.XiaomiCloud()
    cloud.restore_session("42", "test", "token", "renew")
    session.save(cloud)
    monkeypatch.setattr(maps, "restore", lambda: cloud)
    monkeypatch.setattr(cloud, "map_url", lambda *a, **kw: None)
    monkeypatch.setattr(cloud, "refresh", lambda: True)
    with pytest.raises(ValueError, match="Map unavailable"):
        maps.fetch(ROBOT, '{"obj_name":"42/123/0"}')
    session.disconnect()
    with pytest.raises(session.LoginRequired):
        session.save(cloud, renewal=True)
    assert not session.SESSION.exists()
    other = session.XiaomiCloud()
    other.restore_session("43", "test", "other", "renew")
    session.save(other)
    with pytest.raises(session.LoginRequired):
        session.save(cloud, renewal=True)
    assert session.restore().user_id == "43"


def test_login_uses_private_temporary_qr_even_after_interrupted_login(tmp_path, monkeypatch):
    import pytest

    from venom_module_smart_home.xiaomi import session

    monkeypatch.setattr(session, "ROOT", tmp_path)
    (tmp_path / "login.png").write_bytes(b"old")
    monkeypatch.setattr(session.XiaomiCloud, "qr_begin", lambda self: (b"new", None))

    def poll(self, timeout):
        (qr,) = tmp_path.glob("login-*.png")
        assert qr.read_bytes() == b"new"
        assert qr.stat().st_mode & 0o777 == 0o600
        return "expired"

    monkeypatch.setattr(session.XiaomiCloud, "qr_poll", poll)
    with pytest.raises(session.LoginRequired):
        session.login()
    assert not list(tmp_path.glob("login-*.png"))
