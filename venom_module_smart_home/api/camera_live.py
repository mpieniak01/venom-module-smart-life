"""One shared in-memory preview session per camera."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from time import monotonic

from pydantic import BaseModel, ConfigDict

from .camera_follow import MAX_GAP, Direction, Follow, FollowSample

MAX_JPEG = 512_000
FRAME_TIMEOUT = 15
PREVIEW_FRESH_SECONDS = 3


class CameraMovement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    direction: Direction


@dataclass
class _Preview:
    task: asyncio.Task[None] | None = None
    process: asyncio.subprocess.Process | None = None
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    frame: bytes | None = None
    serial: int = 0
    visual_serial: int = 0
    published: float = 0
    follow: Follow | None = None
    viewers: int = 0
    ending: bool = False
    status_changed: Callable[[], None] | None = None

    def publish(self, frame: bytes) -> None:
        if frame != self.frame:
            self.visual_serial += 1
        now = monotonic()
        resumed = self.frame is None or now - self.published >= PREVIEW_FRESH_SECONDS
        self.frame = frame
        self.serial += 1
        self.published = now
        if resumed and self.status_changed:
            self.status_changed()
        self.changed.set()
        self.changed = asyncio.Event()

    async def next_frame(self, after: int) -> tuple[int, bytes]:
        while True:
            if self.ending or self.task is None or self.task.done() or self.task.cancelling():
                raise ValueError("Camera preview ended")
            if self.serial > after and self.frame is not None:
                return self.serial, self.frame
            async with asyncio.timeout(FRAME_TIMEOUT):
                await self.changed.wait()


async def _stop(process: asyncio.subprocess.Process, *, graceful: bool = False) -> None:
    if graceful and process.stdin is not None:
        process.stdin.close()
        with suppress(TimeoutError):
            await asyncio.wait_for(process.wait(), timeout=2)
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
        await process.wait()


async def _discard_output(stream: asyncio.StreamReader) -> None:
    while await stream.read(65_536):
        pass


async def _stop_preview(
    camera: asyncio.subprocess.Process | None,
    encoder: asyncio.subprocess.Process | None,
) -> None:
    # Drain bounded chunks so waiting for FFmpeg cannot stall on a full stdout pipe.
    discard = (
        asyncio.create_task(_discard_output(encoder.stdout))
        if encoder is not None and encoder.stdout is not None else None
    )
    try:
        try:
            if camera is not None:
                await _stop(camera, graceful=True)
        finally:
            if encoder is not None:
                await _stop(encoder)
    finally:
        if discard is not None:
            discard.cancel()
            await asyncio.gather(discard, return_exceptions=True)


class CameraLive:
    def __init__(
        self, executable: str, config: str, ffmpeg: str,
        *, status_changed: Callable[[], None] | None = None,
    ) -> None:
        self.executable = executable
        self.config = config
        self.ffmpeg = ffmpeg
        self.lock = asyncio.Lock()
        self.commands = asyncio.Lock()
        self.manual_revision = 0
        self.manual_commands = 0
        self._preview: _Preview | None = None
        self._managed: asyncio.Task[None] | None = None
        self.status_changed = status_changed or (lambda: None)

    async def _produce(self, preview: _Preview) -> None:
        async with self.lock:
            camera = encoder = None
            try:
                read_fd, write_fd = os.pipe()
                try:
                    encoder = await asyncio.create_subprocess_exec(
                        self.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                        "-probesize", "32768", "-analyzeduration", "0", "-threads", "2",
                        "-f", "hevc", "-i", "pipe:0",
                        "-an", "-vf", "fps=5,scale=960:-2", "-threads", "1",
                        "-c:v", "mjpeg", "-q:v", "5", "-f", "image2pipe", "pipe:1",
                        stdin=read_fd, stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.DEVNULL, limit=MAX_JPEG,
                    )
                    camera = await asyncio.create_subprocess_exec(
                        self.executable, "--live", self.config,
                        stdin=asyncio.subprocess.PIPE, stdout=write_fd,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                    preview.process = camera
                finally:
                    os.close(read_fd)
                    os.close(write_fd)

                assert encoder.stdout is not None
                while True:
                    frame = await asyncio.wait_for(
                        encoder.stdout.readuntil(b"\xff\xd9"), FRAME_TIMEOUT,
                    )
                    if len(frame) <= MAX_JPEG and frame.startswith(b"\xff\xd8"):
                        preview.publish(frame)
            except (OSError, EOFError, asyncio.LimitOverrunError, TimeoutError):
                return
            finally:
                preview.ending = True
                preview.process = None
                preview.frame = None
                preview.changed.set()
                self.status_changed()
                cleanup = asyncio.create_task(_stop_preview(camera, encoder))
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    # Keep the camera lock until both children have exited, even if a viewer leaves.
                    while not cleanup.done():
                        with suppress(asyncio.CancelledError):
                            await asyncio.shield(cleanup)
                    cleanup.result()
                    raise

    def _active(self) -> _Preview | None:
        preview = self._preview
        if (
            preview and not preview.ending and preview.task
            and not (preview.task.done() or preview.task.cancelling())
        ):
            return preview
        return None

    @property
    def preview_active(self) -> bool:
        return self._active() is not None

    @property
    def preview_frame_age(self) -> float | None:
        preview = self._active()
        if preview is None or preview.frame is None:
            return None
        return max(0.0, monotonic() - preview.published)

    async def stream(self, *, existing_only: bool = False) -> AsyncGenerator[bytes, None]:
        preview = self._active()
        if preview is None:
            if existing_only:
                return
            preview = _Preview(status_changed=self.status_changed)
            task = asyncio.create_task(self._produce(preview))

            def done(_: asyncio.Task[None]) -> None:
                preview.changed.set()
                self.status_changed()

            task.add_done_callback(done)
            preview.task = task
            self._preview = preview
            self.status_changed()

        preview.viewers += 1
        try:
            serial = 0
            while True:
                serial, frame = await preview.next_frame(serial)
                header = (
                    "--frame\r\nContent-Type: image/jpeg\r\n"
                    f"Content-Length: {len(frame)}\r\n\r\n"
                )
                yield header.encode("ascii") + frame + b"\r\n"
        except (ValueError, TimeoutError):
            return
        finally:
            preview.viewers -= 1
            if preview.viewers == 0 and preview.task and not preview.task.cancelling():
                preview.task.cancel()
                preview.changed.set()
                self.status_changed()

    async def snapshot(self, capture: Callable[[], Awaitable[bytes]]) -> bytes:
        deadline = asyncio.get_running_loop().time() + FRAME_TIMEOUT
        while preview := self._active():
            try:
                async with asyncio.timeout_at(deadline):
                    _, frame = await preview.next_frame(preview.serial)
                    return frame
            except ValueError:
                continue
        async with self.lock:
            return await capture()

    @contextmanager
    def manual_command(self):
        self.manual_commands += 1
        self.stop_follow()
        try:
            yield
        finally:
            self.manual_commands -= 1

    def stop_follow(self, token: str | None = None) -> None:
        # A manual action also invalidates a concurrent start awaiting HA state.
        if token is None:
            self.manual_revision += 1
        # The C500 protocol only supports discrete steps. Never queue another step.
        preview = self._preview
        if preview and preview.follow and token in (None, preview.follow.token):
            preview.follow = None

    async def follow(self, sample: FollowSample) -> dict[str, str | int | None]:
        preview = self._active()
        now = monotonic()
        if (
            self.manual_commands or not preview or not preview.viewers or not preview.frame
            or now - preview.published > 1 or self.commands.locked()
            or not preview.process or not preview.process.stdin
        ):
            raise ValueError("No current preview")
        follow = preview.follow
        if sample.token is None:
            if follow and now - follow.updated < MAX_GAP:
                raise ValueError("Camera already follows another target")
            preview.follow = Follow(sample, now, preview.visual_serial)
            return preview.follow.response(None)
        if not follow or sample.token != follow.token:
            raise ValueError("No active target")
        async with self.commands:
            direction = follow.update(sample, now, preview.visual_serial)
            if direction:
                stream = preview.process.stdin
                stream.write(direction.encode("ascii") + b"\n")
                await asyncio.wait_for(stream.drain(), 0.5)
            if follow.state == "limit":
                self.stop_follow(follow.token)
            return follow.response(direction)

    async def move(self, direction: Direction, execute: Callable[..., Awaitable[bytes]]) -> None:
        self.stop_follow()
        async with self.commands:
            preview = self._active()
            if preview:
                try:
                    await preview.next_frame(0)
                except (ValueError, TimeoutError):
                    # A failed preview must release the camera before a standalone move.
                    task = preview.task
                    if task and not task.done() and not task.cancelling() and not preview.ending:
                        task.cancel()
                        preview.changed.set()
                else:
                    process = preview.process
                    if process is not None and process.stdin is not None:
                        process.stdin.write(direction.encode("ascii") + b"\n")
                        await asyncio.wait_for(process.stdin.drain(), FRAME_TIMEOUT)
                        return
            async with self.lock:
                await execute(self.executable, "--move", direction, self.config)

    def maintain_preview(self) -> None:
        """Keep the shared preview alive while the configured camera is powered."""
        if self._managed is None or self._managed.done():
            self._managed = asyncio.create_task(self._maintain_preview())

    async def _maintain_preview(self) -> None:
        while True:
            async for _ in self.stream():
                pass
            await asyncio.sleep(5)

    async def close(self) -> None:
        if self._managed is not None:
            task, self._managed = self._managed, None
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if self._preview and self._preview.task:
            task = self._preview.task
            if not task.cancelling():
                task.cancel()
                self._preview.changed.set()
            await asyncio.shield(asyncio.gather(task, return_exceptions=True))
