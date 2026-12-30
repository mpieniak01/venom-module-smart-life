"""Event-triggered, in-memory camera analysis for Smart Life."""

from __future__ import annotations

import asyncio
import base64
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .camera_live import CameraLive
from .ha_socket import state_changes

MODEL = "gemma4:e4b"
LABELS = ("readable", "dark", "uncertain")
SCHEMA = {
    "type": "object",
    "properties": {"readability": {"type": "string", "enum": list(LABELS)}},
    "required": ["readability"],
    "additionalProperties": False,
}
Status = Literal[
    "waiting", "camera_off", "ha_unavailable", "capturing", "analyzing",
    "ready", "stream_error", "model_error",
]


class CameraAnalysisConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_entity_id: Annotated[str, Field(pattern=r"^event\.[a-z0-9_]+$")]
    rtsp_url: Annotated[str, Field(max_length=250)] | None = None
    snapshot_executable: Path | None = None
    snapshot_config: Path | None = None
    live_view: bool = False
    ffmpeg_executable: Annotated[str, Field(min_length=1, max_length=400)] = "ffmpeg"

    @field_validator("rtsp_url")
    @classmethod
    def validate_local_stream(cls, value: str | None) -> str | None:
        if value is None:
            return value
        stream = urlsplit(value)
        if (
            stream.scheme != "rtsp" or stream.hostname not in {"127.0.0.1", "::1", "localhost"}
            or stream.username or stream.password or stream.query or stream.fragment
            or not stream.path.strip("/") or not stream.port
        ):
            raise ValueError("Camera analysis requires a loopback RTSP stream")
        return value

    @model_validator(mode="after")
    def validate_capture_source(self) -> CameraAnalysisConfig:
        direct = self.snapshot_executable is not None or self.snapshot_config is not None
        if self.live_view and not direct:
            raise ValueError("Live camera preview requires a direct camera source")
        if not direct:
            if self.rtsp_url is None:
                raise ValueError("A camera analysis source is required")
        elif (
            self.rtsp_url is not None or self.snapshot_executable is None
            or self.snapshot_config is None
            or not self.snapshot_executable.is_absolute() or not self.snapshot_config.is_absolute()
        ):
            raise ValueError("A direct camera source requires both absolute paths and no RTSP URL")
        return self


class CameraAnalysisView(BaseModel):
    status: Status = "waiting"
    model: str = MODEL
    event_type: str | None = None
    event_at: datetime | None = None
    captured_at: datetime | None = None
    capture_ms: int | None = None
    total_ms: int | None = None
    image: str | None = None
    readability: Literal["readable", "dark", "uncertain"] | None = None


async def capture_process(
    *command: str, data: bytes | None = None, timeout: int = 20,
) -> bytes:
    process = await asyncio.create_subprocess_exec(
        *command, stdin=asyncio.subprocess.PIPE if data is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(data), timeout=timeout)
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    if process.returncode:
        raise ValueError("Camera capture process failed")
    return output


async def capture_jpeg(config: CameraAnalysisConfig) -> bytes:
    raw_frame = None
    if config.snapshot_executable and config.snapshot_config:
        raw_frame = await capture_process(
            str(config.snapshot_executable), str(config.snapshot_config),
        )
        if not 0 < len(raw_frame) <= 4 * 1024 * 1024:
            raise ValueError("Invalid direct camera frame")
        source = ("-f", "hevc", "-i", "pipe:0")
    else:
        source = ("-rtsp_transport", "tcp", "-timeout", "10000000", "-i", config.rtsp_url or "")
    jpeg = await capture_process(
        config.ffmpeg_executable, "-nostdin", "-hide_banner", "-loglevel", "error", *source,
        "-map", "0:v:0", "-an", "-frames:v", "1",
        "-vf", "scale=960:-2", "-c:v", "mjpeg", "-f", "image2pipe", "pipe:1",
        data=raw_frame, timeout=8 if raw_frame is not None else 20,
    )
    if (
        len(jpeg) > 512_000
        or not jpeg.startswith(bytes.fromhex("ffd8")) or not jpeg.endswith(bytes.fromhex("ffd9"))
    ):
        raise ValueError("Invalid camera JPEG")
    return jpeg


async def read_with_gemma(image: str) -> str:
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:11434", trust_env=False, timeout=50,
    ) as client:
        response = await client.post("/api/chat", json={
            "model": MODEL, "stream": False, "think": False, "format": SCHEMA,
            "messages": [{
                "role": "user",
                "content": (
                    "Classify image readability only. Use readable if details are distinguishable, "
                    "dark if too dark, uncertain otherwise. "
                    "Do not describe the scene or identify people."
                ),
                "images": [image],
            }],
            "options": {"temperature": 0, "num_predict": 128},
        })
        response.raise_for_status()
        label = json.loads(response.json()["message"]["content"])["readability"]
        if label not in LABELS:
            raise ValueError("Unknown readability")
        return label


class CameraMonitor:
    def __init__(self, config: CameraAnalysisConfig, camera_entity: str) -> None:
        self.config = config
        self.camera_entity = camera_entity
        self.view = CameraAnalysisView()
        self.last_event: datetime | None = None
        self.live = (
            CameraLive(
                str(config.snapshot_executable), str(config.snapshot_config),
                config.ffmpeg_executable,
            )
            if config.live_view else None
        )

    async def read_state(self, client: httpx.AsyncClient, entity: str) -> dict:
        response = await client.get(f"states/{entity}")
        response.raise_for_status()
        return response.json()

    async def update(self, client: httpx.AsyncClient, armed_at: datetime) -> None:
        power, event = await asyncio.gather(
            self.read_state(client, self.camera_entity),
            self.read_state(client, self.config.event_entity_id),
        )
        if power.get("state") != "on":
            powered_off = power.get("state") == "off"
            if powered_off and self.live:
                await self.live.close()
            self.view = CameraAnalysisView(
                status="camera_off" if powered_off else "ha_unavailable",
            )
            return
        auto_preview = os.getenv("SMART_LIFE_CAMERA_AUTO_PREVIEW", "").lower()
        if self.live and auto_preview in {"1", "true", "yes", "on"}:
            self.live.maintain_preview()
        if self.view.status in ("camera_off", "ha_unavailable"):
            self.view = CameraAnalysisView()
        event_type = event.get("attributes", {}).get("event_type")
        if event_type != "Key Area Human":
            return
        try:
            event_at = datetime.fromisoformat(event["state"])
        except (ValueError, KeyError, TypeError):
            return
        if (
            event_at.tzinfo is None or event_at < armed_at
            or (self.last_event is not None and event_at <= self.last_event)
            or not -1 <= (datetime.now(timezone.utc) - event_at).total_seconds() <= 20
        ):
            return
        self.last_event = event_at
        await self.analyze_event(client, event_type, event_at)

    async def analyze_event(
        self, client: httpx.AsyncClient, event_type: str, event_at: datetime,
    ) -> None:
        clock = asyncio.get_running_loop()
        start = clock.time()
        self.view = CameraAnalysisView(status="capturing", event_type=event_type, event_at=event_at)
        try:
            if self.live:
                jpeg = await self.live.snapshot(lambda: capture_jpeg(self.config))
            else:
                jpeg = await capture_jpeg(self.config)
        except (OSError, TimeoutError, ValueError):
            self.view.status = "stream_error"
            return
        if (await self.read_state(client, self.camera_entity)).get("state") != "on":
            self.view = CameraAnalysisView(status="camera_off")
            return
        image = base64.b64encode(jpeg).decode("ascii")
        self.view = self.view.model_copy(update={
            "status": "analyzing", "image": image,
            "captured_at": datetime.now(timezone.utc),
            "capture_ms": round((clock.time() - start) * 1000),
        })
        try:
            result = await read_with_gemma(image)
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            self.view.status = "model_error"
        else:
            if (await self.read_state(client, self.camera_entity)).get("state") != "on":
                self.view = CameraAnalysisView(status="camera_off")
                return
            self.view = self.view.model_copy(update={
                "status": "ready", "readability": result,
                "total_ms": round((clock.time() - start) * 1000),
            })

    async def listen(self, client: httpx.AsyncClient, token: str) -> None:
        subscribed = [self.camera_entity, self.config.event_entity_id]
        while True:
            try:
                armed_at = datetime.now(timezone.utc)
                async for message in state_changes(token, subscribed):
                    if message.startswith(("event: ready", "event: change")):
                        await self.update(client, armed_at)
            except (httpx.HTTPError, ValueError):
                pass
            if self.live:
                await self.live.close()
            self.view = CameraAnalysisView(status="ha_unavailable")
            await asyncio.sleep(5)
