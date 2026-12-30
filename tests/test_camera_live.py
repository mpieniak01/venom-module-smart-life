from __future__ import annotations

import asyncio
import sys
from contextlib import aclosing
from pathlib import Path
from types import SimpleNamespace

from venom_module_smart_home.api import camera_live
from venom_module_smart_home.api.camera_live import CameraLive


def executable(path: Path, code: str) -> str:
    path.write_text(f"#!{sys.executable}\n{code}")
    path.chmod(0o700)
    return str(path)


def test_preview_shares_camera_with_movement_and_event_frames_until_last_viewer_closes(
    tmp_path, monkeypatch,
):
    camera = executable(
        tmp_path / "camera",
        "import sys\n"
        "print('initial', flush=True)\n"
        "for direction in sys.stdin:\n"
        "    print(direction.strip(), flush=True)\n",
    )
    encoder = executable(
        tmp_path / "encoder",
        "import sys\n"
        "for line in sys.stdin.buffer:\n"
        "    sys.stdout.buffer.write(b'\\xff\\xd8' + line.strip() + b'\\xff\\xd9')\n"
        "    sys.stdout.buffer.flush()\n",
    )
    live = CameraLive(camera, "test-config", encoder)

    async def fallback(*command: str) -> bytes:
        assert command == (camera, "--move", "right", "test-config")
        return b""

    async def exercise() -> None:
        try:
            async with asyncio.timeout(8):
                assert not live.preview_active
                async with aclosing(live.stream(existing_only=True)) as inactive:
                    assert await anext(inactive, None) is None
                assert not live.preview_active
                async with aclosing(live.stream()) as first:
                    assert b"\xff\xd8initial\xff\xd9" in await anext(first)
                    assert live.preview_active
                    async with aclosing(live.stream(existing_only=True)) as second:
                        assert b"\xff\xd8initial\xff\xd9" in await anext(second)
                        preview = live._preview
                        assert preview is not None
                        waiting = asyncio.Event()
                        next_frame = preview.next_frame

                        async def observe_frame(after):
                            waiting.set()
                            return await next_frame(after)

                        monkeypatch.setattr(preview, "next_frame", observe_frame)
                        pending = asyncio.create_task(live.snapshot(fallback))
                        await waiting.wait()
                        await live.move("left", fallback)
                        assert b"\xff\xd8left\xff\xd9" in await anext(second)
                        assert await pending == b"\xff\xd8left\xff\xd9"
                        assert b"\xff\xd8left\xff\xd9" in await anext(first)
                    await live.move("up", fallback)
                    assert b"\xff\xd8up\xff\xd9" in await anext(first)
                async with live.lock:
                    pass
                await live.move("right", fallback)
                live.maintain_preview()
                await asyncio.sleep(0)
                async with aclosing(live.stream(existing_only=True)) as first:
                    assert b"\xff\xd8initial\xff\xd9" in await anext(first)
                    async with aclosing(live.stream(existing_only=True)) as second:
                        assert b"\xff\xd8initial\xff\xd9" in await anext(second)
                assert live.preview_active
                assert live._preview.viewers == 1
                await live.close()
                assert not live.preview_active
        finally:
            await live.close()

    asyncio.run(exercise())



def test_managed_preview_closes_when_waiting_frame_is_published_concurrently(monkeypatch):
    live = CameraLive("camera", "test-config", "ffmpeg")
    waiting = asyncio.Event()
    produced = asyncio.Event()

    class ObservedEvent(asyncio.Event):
        async def wait(self):
            waiting.set()
            return await super().wait()

    async def produce(preview):
        try:
            preview.publish(b"initial")
            preview.changed = ObservedEvent()
            produced.set()
            await asyncio.Future()
        finally:
            preview.ending = True
            preview.changed.set()

    monkeypatch.setattr(live, "_produce", produce)

    async def exercise():
        async with asyncio.timeout(2):
            live.maintain_preview()
            await produced.wait()
            await waiting.wait()
            preview = live._preview
            assert preview is not None
            managed = live._managed
            assert managed is not None
            # Complete the pending frame await just before close cancels its waiter.
            preview.publish(b"next")
            close = asyncio.create_task(live.close())
            await close
            assert managed.cancelled()
            assert not live.preview_active

    asyncio.run(exercise())


def test_viewer_cancellation_waits_for_both_preview_processes(tmp_path, monkeypatch):
    camera = executable(
        tmp_path / "camera",
        "import sys, time\n"
        "print('initial', flush=True)\n"
        "for direction in sys.stdin:\n"
        "    print(direction.strip(), flush=True)\n"
        "time.sleep(60)\n",
    )
    encoder = executable(
        tmp_path / "encoder",
        "import sys, time\n"
        "sys.stdin.buffer.readline()\n"
        "sys.stdout.buffer.write(b'\\xff\\xd8initial\\xff\\xd9')\n"
        "sys.stdout.buffer.flush()\n"
        "sys.stdin.buffer.readline()\n"
        "sys.stdout.close()\n"
        "import os\n"
        "os.close(1)\n"
        "time.sleep(60)\n",
    )
    live = CameraLive(camera, "test-config", encoder)
    cleanup_started = asyncio.Event()
    release_cleanup = asyncio.Event()
    stopped = []
    stop = camera_live._stop

    async def pause_stop(process, *, graceful=False):
        if graceful:
            cleanup_started.set()
            await release_cleanup.wait()
        await stop(process)
        stopped.append(process)

    async def fallback(*_args):
        raise AssertionError("Expected movement to use the preview process")

    monkeypatch.setattr(camera_live, "_stop", pause_stop)

    async def exercise():
        try:
            async with asyncio.timeout(8):
                async with aclosing(live.stream()) as stream:
                    assert b"\xff\xd8initial\xff\xd9" in await anext(stream)
                    await live.move("right", fallback)
                    await cleanup_started.wait()
                assert live.lock.locked()
                release_cleanup.set()
                async with live.lock:
                    assert len(stopped) == 2
                    assert all(process.returncode is not None for process in stopped)
        finally:
            release_cleanup.set()
            await live.close()

    asyncio.run(exercise())


def test_snapshot_switches_to_new_preview_when_previous_viewer_leaves(monkeypatch):
    live = CameraLive("camera", "test-config", "ffmpeg")
    waiting_on_old = asyncio.Event()
    waiting_on_new = asyncio.Event()
    old_ended = asyncio.Event()

    async def produce(preview):
        async with live.lock:
            preview.publish(b"initial")
            await asyncio.Future()

    async def fallback():
        raise AssertionError("A new preview has a fresh frame")

    async def old_frame(_after):
        waiting_on_old.set()
        await old_ended.wait()
        raise ValueError("Camera preview ended")

    monkeypatch.setattr(live, "_produce", produce)

    async def exercise():
        pending = None
        try:
            async with asyncio.timeout(4):
                async with aclosing(live.stream()) as first:
                    assert b"initial" in await anext(first)
                    assert live._preview is not None
                    monkeypatch.setattr(live._preview, "next_frame", old_frame)
                    pending = asyncio.create_task(live.snapshot(fallback))
                    await waiting_on_old.wait()
                async with aclosing(live.stream()) as second:
                    assert b"initial" in await anext(second)
                    preview = live._preview
                    assert preview is not None
                    original = preview.next_frame

                    async def new_frame(after):
                        waiting_on_new.set()
                        return await original(after)

                    monkeypatch.setattr(preview, "next_frame", new_frame)
                    old_ended.set()
                    await waiting_on_new.wait()
                    preview.publish(b"fresh frame")
                    assert await pending == b"fresh frame"
        finally:
            if pending is not None:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
            await live.close()

    asyncio.run(exercise())


def test_live_response_requires_a_first_frame_and_releases_viewer(monkeypatch):
    import pytest
    from fastapi import HTTPException

    from venom_module_smart_home.api import smart_home

    closed = []
    frames = []

    class Live:
        preview_active = True
        preview_frame_age = 0.1

        async def stream(self, *, existing_only=False):
            try:
                if existing_only:
                    return
                for frame in frames:
                    yield frame
            finally:
                closed.append(True)

    async def powered(*args):
        return Live()

    monkeypatch.setattr(smart_home, "powered_camera_live", powered)
    monkeypatch.setattr(
        smart_home, "configured_camera_monitor",
        lambda *_: SimpleNamespace(live=Live(), power_state="on"),
    )

    async def exercise():
        with pytest.raises(HTTPException) as error:
            await smart_home.camera_live_view("switch.camera", None)
        assert error.value.status_code == 503
        assert error.value.detail == "camera_stream_unavailable"
        frames.extend([b"first", b"second"])
        response = await smart_home.camera_live_view("switch.camera", None)
        assert [part async for part in response.body_iterator] == frames
        response = await smart_home.camera_live_view("switch.camera", None)
        assert await anext(response.body_iterator) == b"first"
        await response.background()
        assert len(closed) == 3
        with pytest.raises(HTTPException) as inactive:
            await smart_home.camera_live_view("switch.camera", None, existing_only=True)
        assert inactive.value.status_code == 409
        assert inactive.value.detail == "camera_preview_inactive"

    asyncio.run(exercise())


def test_preview_can_try_local_camera_when_ha_state_is_unknown(monkeypatch):
    from contextlib import asynccontextmanager

    import pytest
    from fastapi import HTTPException

    from venom_module_smart_home.api import smart_home

    class Live:
        preview_active = True

    live = Live()
    power = "unavailable"

    @asynccontextmanager
    async def client(_token):
        yield object()

    async def read(_client, _entity):
        return power, {}

    monitor = SimpleNamespace(live=live, power_state=None)
    monkeypatch.setattr(smart_home, "configured_camera_monitor", lambda *_: monitor)
    monkeypatch.setattr(smart_home, "load_config", lambda: (None, "token"))
    monkeypatch.setattr(smart_home, "home_assistant_client", client)
    monkeypatch.setattr(smart_home, "read_entity", read)

    async def exercise():
        nonlocal power
        assert await smart_home.powered_camera_live("switch.camera", None, True) is live
        with pytest.raises(HTTPException) as unavailable:
            await smart_home.powered_camera_live("switch.camera", None)
        assert unavailable.value.status_code == 409
        power = "off"
        with pytest.raises(HTTPException) as off:
            await smart_home.powered_camera_live("switch.camera", None, True)
        assert off.value.status_code == 409
        with pytest.raises(HTTPException) as inactive:
            await smart_home.camera_live_view("switch.camera", None, existing_only=True)
        assert inactive.value.status_code == 409
        assert inactive.value.detail == "camera_control_unavailable"

    asyncio.run(exercise())


def test_existing_preview_uses_only_confirmed_cached_power(monkeypatch):
    import pytest
    from fastapi import HTTPException

    from venom_module_smart_home.api import smart_home

    class Live:
        preview_active = True
        preview_frame_age = 0.1

        async def stream(self, *, existing_only=False):
            assert existing_only
            yield b"existing frame"

    live = Live()
    external_reads = 0

    async def powered(*_args):
        nonlocal external_reads
        external_reads += 1
        raise HTTPException(502, detail="home_assistant_unreachable")

    monitor = SimpleNamespace(live=live, power_state=None)
    monkeypatch.setattr(smart_home, "configured_camera_monitor", lambda *_: monitor)
    monkeypatch.setattr(smart_home, "powered_camera_live", powered)

    async def exercise():
        monitor.power_state = "on"
        for _ in range(2):
            response = await smart_home.camera_live_view("switch.camera", None, existing_only=True)
            assert [part async for part in response.body_iterator] == [b"existing frame"]
            await response.background()
        assert external_reads == 0
        monitor.power_state = "off"
        with pytest.raises(HTTPException) as off:
            await smart_home.camera_live_view("switch.camera", None, existing_only=True)
        assert off.value.detail == "camera_control_unavailable"
        assert external_reads == 0
        for state in (None, "unavailable"):
            monitor.power_state = state
            with pytest.raises(HTTPException) as unknown:
                await smart_home.camera_live_view("switch.camera", None, existing_only=True)
            assert unknown.value.detail == "camera_control_unavailable"
        assert external_reads == 0
        with pytest.raises(HTTPException) as explicit:
            await smart_home.camera_live_view("switch.camera", None)
        assert explicit.value.detail == "home_assistant_unreachable"
        assert external_reads == 1

        monitor.power_state = "on"
        for age in (None, smart_home.PREVIEW_FRESH_SECONDS):
            live.preview_frame_age = age
            with pytest.raises(HTTPException) as expired:
                await smart_home.camera_live_view("switch.camera", None, existing_only=True)
            assert expired.value.detail == "camera_preview_inactive"
        assert external_reads == 1

        live.preview_active = False
        with pytest.raises(HTTPException) as inactive:
            await smart_home.camera_live_view("switch.camera", None, existing_only=True)
        assert inactive.value.detail == "camera_preview_inactive"

    asyncio.run(exercise())


def test_managed_preview_failure_preserves_standalone_movement(monkeypatch):
    live = CameraLive("camera", "config", "encoder")
    started = asyncio.Event()
    release = asyncio.Event()
    commands = []

    async def produce(preview):
        async with live.lock:
            started.set()
            await release.wait()

    async def failed_frame(_after):
        raise TimeoutError("No first frame")

    async def fallback(*command):
        assert live.lock.locked()
        assert not live.preview_active
        commands.append(command)
        return b""

    monkeypatch.setattr(live, "_produce", produce)

    async def exercise():
        try:
            async with asyncio.timeout(4):
                live.maintain_preview()
                await started.wait()
                assert live._preview is not None
                monkeypatch.setattr(live._preview, "next_frame", failed_frame)
                await live.move("right", fallback)
                assert commands == [("camera", "--move", "right", "config")]
        finally:
            release.set()
            await live.close()

    asyncio.run(exercise())
