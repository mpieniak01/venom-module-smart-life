"""No device or subprocess. The preview and HA state are in-memory fakes."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from test_camera_control import CAMERA, ROOT, camera_client  # noqa: F401

from venom_module_smart_home.api import camera_live, smart_home

FOLLOW = ROOT.replace("camera-control", "camera-analysis/follow")
SAMPLE = {
    "source_id": "xiaomi",
    "session_id": "preview",
    "track_id": 4,
    "profile": "hog",
    "origin": "upload",
    "sequence": 1,
    "captured_ms": 100,
    "center_offset": [0.7, 0],
}


def preview(client, monkeypatch):
    camera = camera_live.CameraLive("unused", "unused", "unused")
    stdin = Mock(drain=AsyncMock())
    item = camera_live._Preview(
        viewers=1,
        task=Mock(done=lambda: False, cancelling=lambda: False),
        process=SimpleNamespace(stdin=stdin),
    )
    camera._preview = item
    client.app.state.smart_life_camera_monitors = {CAMERA: SimpleNamespace(live=camera)}
    clock = [10.0]
    monkeypatch.setattr(camera_live, "monotonic", lambda: clock[0])
    item.publish(b"first")
    return item, stdin.write, clock


def test_follow_is_opt_in_live_only_and_yields_to_manual_control(camera_client, monkeypatch):  # noqa: F811
    client, states, _ = camera_client
    assert client.post(FOLLOW, json=SAMPLE).status_code == 404
    item, write, clock = preview(client, monkeypatch)
    for values in ({"origin": "demo"}, {"source_id": "usb"}, {"center_offset": [2, 1]}):
        assert client.post(FOLLOW, json=SAMPLE | values).status_code == 422
    states["switch.patrol"] = "on"
    assert client.post(FOLLOW, json=SAMPLE).status_code == 409
    states["switch.patrol"] = "off"
    token = client.post(FOLLOW, json=SAMPLE).json()["token"]
    assert client.post(FOLLOW, json=SAMPLE).status_code == 409
    assert client.post(FOLLOW, json={"stop": "x" * 32}).is_success
    assert item.follow.token == token

    def track(i, x, y):
        return client.post(
            FOLLOW,
            json={
                **SAMPLE,
                "token": token,
                "sequence": i,
                "captured_ms": i * 350,
                "center_offset": [x, y],
            },
        )

    item.publish(b"first")
    assert track(2, 0.6, 0).json()["direction"] is None  # same JPEG
    item.publish(b"next")
    assert track(3, -0.1, 0.2).json()["direction"] is None
    write.assert_not_called()
    assert track(4, -0.7, 0).json()["direction"] is None
    item.publish(b"left 1")
    assert track(5, -0.7, 0).json()["state"] == "confirming"
    item.publish(b"left 2")
    assert track(6, -0.7, 0).json()["direction"] == "left"
    write.assert_called_once_with(b"left\n")
    item.publish(b"more")
    assert track(7, 0, 0.8).json()["state"] == "settling"
    clock[0] += 0.7
    item.publish(b"down")
    assert track(8, 0, 0.8).json()["direction"] is None
    clock[0] += 1.3
    item.publish(b"last")
    assert track(9, 0, 0.8).json()["direction"] == "down"
    assert client.post(FOLLOW.replace("follow", "move"), json={"direction": "up"}).is_success
    assert track(10, 0.5, 0).status_code == 409
    write.assert_called_with(b"up\n")
    assert item.follow is None


def test_stop_stale_target_and_limits_do_not_reacquire(camera_client, monkeypatch):  # noqa: F811
    client, _, _ = camera_client
    item, write, clock = preview(client, monkeypatch)
    for failure in ("stop", "age", "budget", "target", "session", "stale", "preset", "closed"):
        item.publish(b"fresh")
        token = client.post(FOLLOW, json=SAMPLE).json()["token"]
        body = SAMPLE | {"token": token, "sequence": 2, "captured_ms": 500}
        if failure == "stop":
            assert client.post(FOLLOW, json={"stop": token}).is_success
        elif failure == "age":
            clock[0] += 3
        elif failure == "budget":
            item.follow.steps = 20
        elif failure == "target":
            body["track_id"] = 5
        elif failure == "session":
            body["session_id"] = "other"
        elif failure == "stale":
            body["sequence"] = 1
        elif failure == "preset":
            assert client.post(ROOT, json={"action": "preset", "position": 3}).is_success
        else:
            item.viewers = 0
        item.publish(b"new")
        assert client.post(FOLLOW, json=body).status_code == 409
        assert item.follow is None
    write.assert_not_called()


def test_manual_priority_while_reading_patrol_state(camera_client, monkeypatch):  # noqa: F811
    client, _, _ = camera_client
    preview(client, monkeypatch)
    live = client.app.state.smart_life_camera_monitors[CAMERA].live
    original = smart_home.read_camera_controls

    async def preempt(*args):
        live.stop_follow()
        return await original(*args)

    monkeypatch.setattr(smart_home, "read_camera_controls", preempt)
    assert client.post(FOLLOW, json=SAMPLE).json()["detail"] == "camera_follow_preempted"
    assert live._preview.follow is None


def test_continuous_follow_moving_target_and_loss(camera_client, monkeypatch):  # noqa: F811
    client, _, _ = camera_client
    item, write, clock = preview(client, monkeypatch)
    first = SAMPLE | {"label": "person", "score": 0.8}
    assert client.post(FOLLOW, json=first | {"score": 0.5}).status_code == 409
    session = client.post(FOLLOW, json=first).json()
    assert session["state"] == "confirming"
    token = session["token"]
    seq = 1

    def track(x, y, **values):
        nonlocal seq
        seq += 1
        clock[0] += 0.35
        item.publish(bytes([seq]))
        return client.post(FOLLOW, json={
            **first, "sequence": seq, "token": token, "captured_ms": 350 * seq,
            "center_offset": [x, y], **values,
        }).json()

    assert track(0.55, 0)["direction"] == "right"
    assert track(-0.45, 0)["state"] == "settling"  # blur during step
    assert track(0.05, 0)["state"] == "centered"
    assert track(-0.4, 0)["direction"] is None  # one noisy sample
    assert track(0, -0.4)["state"] == "confirming"
    assert track(0, -0.5)["direction"] == "up"
    assert track(0, -0.4)["state"] == "settling"
    assert track(0.1, 0)["state"] == "centered"
    assert track(-0.3, 0)["direction"] is None
    assert track(-0.5, 0, score=0.46)["state"] == "uncertain"
    assert track(-0.6, 0)["direction"] is None
    assert track(-0.7, 0)["direction"] == "left"
    assert track(-0.7, 0, label="cup")["detail"] == "camera_follow_unavailable"
    assert track(-0.7, 0)["detail"] == "camera_follow_unavailable"
    assert not item.follow
    assert [c.args for c in write.call_args_list] == [(b"right\n",), (b"up\n",), (b"left\n",)]


def test_last_step_ends_follow_and_weak_signal_expires(camera_client, monkeypatch):  # noqa: F811
    client, _, _ = camera_client
    item, write, clock = preview(client, monkeypatch)
    first = SAMPLE | {"score": 0.75, "label": "chair"}
    session = client.post(FOLLOW, json=first).json()
    item.follow.steps = session["limit"] - 1
    item.publish(b"2")
    last = first | {"sequence": 2, "token": session["token"], "captured_ms": 300}
    result = client.post(FOLLOW, json=last).json()
    assert result["steps"] == result["limit"] == 20
    assert result["state"] == "limit"
    assert not item.follow
    assert client.post(FOLLOW, json=last).status_code == 409
    session = client.post(FOLLOW, json=first).json()
    clock[0] += 1.1
    item.publish(b"3")
    weak = last | {"token": session["token"], "score": 0.45}
    assert client.post(FOLLOW, json=weak).status_code == 409
    write.assert_called_once_with(b"right\n")
