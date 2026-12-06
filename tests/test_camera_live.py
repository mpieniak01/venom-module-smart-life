from __future__ import annotations

import asyncio
import sys
from contextlib import aclosing
from pathlib import Path

from venom_module_smart_home.api.camera_live import CameraLive


def executable(path: Path, code: str) -> str:
    path.write_text(f"#!{sys.executable}\n{code}")
    path.chmod(0o700)
    return str(path)


def test_preview_shares_camera_with_movement_and_event_frames_until_last_viewer_closes(tmp_path):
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
        async with asyncio.timeout(8):
            async with aclosing(live.stream()) as first:
                assert b"\xff\xd8initial\xff\xd9" in await anext(first)
                async with aclosing(live.stream()) as second:
                    assert b"\xff\xd8initial\xff\xd9" in await anext(second)
                    pending = asyncio.create_task(live.snapshot(fallback))
                    await asyncio.sleep(0)
                    await live.move("left", fallback)
                    assert b"\xff\xd8left\xff\xd9" in await anext(second)
                    assert await pending == b"\xff\xd8left\xff\xd9"
                    assert b"\xff\xd8left\xff\xd9" in await anext(first)
                await live.move("up", fallback)
                assert b"\xff\xd8up\xff\xd9" in await anext(first)
            await live.close()
            assert not live.lock.locked()
            await live.move("right", fallback)

    asyncio.run(exercise())
