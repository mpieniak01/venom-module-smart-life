"""Private HTTPS receiver for Life Dashboard Health Connect data."""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import FastAPI, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool
from venom_core.core.module_data_policy import (
    ensure_module_mutation_allowed,
    resolve_module_state_path,
)

from ..activity_diagnostics import store_delivery
from ..activity_life_dashboard import SyncBatch, parse_sync
from ..activity_store import (
    activity_timezone_name,
    open_store,
    record_health_deletions,
)

SYNC_PATH = "/api/v1/smart-home/activity/sync"
_MAX_BYTES = 10 * 1024 * 1024
_NO_STORE = {"Cache-Control": "no-store"}


def _error(status: int, code: str) -> HTTPException:
    return HTTPException(status, detail=code, headers=_NO_STORE)


async def _body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isascii() or not declared.isdecimal()):
        raise _error(400, "invalid_body_length")
    if declared is not None and (len(declared) > 8 or int(declared) > _MAX_BYTES):
        raise _error(413, "activity_payload_too_large")

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > _MAX_BYTES:
            raise _error(413, "activity_payload_too_large")
        body.extend(chunk)
    return bytes(body)


def _store(batch: SyncBatch) -> None:
    ensure_module_mutation_allowed(module_id="smart_home", operation_name="activity_sync")
    path = resolve_module_state_path(module_id="smart_home", file_name="activity.sqlite3")
    with open_store(path) as connection:
        saved = record_health_deletions(
            connection, batch.deleted, batch.generation, batch.sequence, batch.revision
        )
        store_delivery(connection, batch, saved)


def _signing_secret() -> bytes:
    location = os.getenv("VENOM_SMART_HOME_ACTIVITY_SYNC_SECRET_FILE", "").strip()
    if not location:
        raise RuntimeError("Set VENOM_SMART_HOME_ACTIVITY_SYNC_SECRET_FILE")
    with Path(location).expanduser().open("rb") as stream:
        secret = stream.read(4097).decode("utf-8").strip().encode("utf-8")
    if not 32 <= len(secret) <= 4096:
        raise RuntimeError("Activity signing secret must contain between 32 and 4096 UTF-8 bytes")
    return secret


def create_app() -> FastAPI:
    """Serve the signed receiver independently of the Smart Home read API."""
    secret = _signing_secret()
    try:
        zone = ZoneInfo(activity_timezone_name())
    except ZoneInfoNotFoundError as exc:
        raise RuntimeError("Invalid VENOM_SMART_HOME_ACTIVITY_TIMEZONE") from exc

    raw_generation = os.getenv("VENOM_SMART_HOME_ACTIVITY_SYNC_GENERATION", "").strip() or "0"
    if not raw_generation.isascii() or not raw_generation.isdecimal() or len(raw_generation) > 18:
        raise RuntimeError(
            "VENOM_SMART_HOME_ACTIVITY_SYNC_GENERATION must be a non-negative integer"
        )
    generation = int(raw_generation)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.post(SYNC_PATH, status_code=204)
    async def receive(request: Request) -> Response:
        if request.url.scheme != "https":
            raise _error(403, "activity_sync_requires_https")
        signatures = request.headers.getlist("x-signature")
        if len(signatures) != 1 or len(signatures[0]) != 71:
            raise _error(401, "invalid_activity_signature")
        body = await _body(request)
        expected = b"sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest().encode("ascii")
        if not hmac.compare_digest(expected, signatures[0].encode("latin-1")):
            raise _error(401, "invalid_activity_signature")

        try:
            batch = await run_in_threadpool(parse_sync, body, zone, generation)
        except (ValueError, OverflowError) as exc:
            logging.getLogger("uvicorn.error").warning("activity_sync rejected status=422")
            raise _error(422, "invalid_activity_snapshot") from exc
        if batch is not None:
            try:
                await run_in_threadpool(_store, batch)
            except PermissionError as exc:
                raise _error(403, "activity_mutation_disabled") from exc
            except (OSError, sqlite3.Error, ValueError) as exc:
                logging.getLogger("uvicorn.error").warning("activity_sync storage status=503")
                raise _error(503, "activity_storage_unavailable") from exc
        return Response(status_code=204, headers=_NO_STORE)

    return app
