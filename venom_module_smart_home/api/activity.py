from __future__ import annotations

import logging
import os
import re
import sqlite3
from typing import Literal
from zoneinfo import ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Request, Response
from venom_core.api.transport_access import is_localhost_request, require_operator_request
from venom_core.core.module_data_policy import resolve_module_state_path

from ..activity_store import activity_data, activity_timezone_name
from .operator_access import is_same_origin_request

logger = logging.getLogger(__name__)
_LOOPBACK_HOST = re.compile(
    r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?", re.IGNORECASE | re.ASCII
)
router = APIRouter(prefix="/activity")
Period = Literal["24h", "7d", "30d", "90d", "all"]
NO_STORE = {"Cache-Control": "no-store"}


def activity_enabled() -> bool:
    value = os.getenv("VENOM_SMART_HOME_ACTIVITY_ENABLED", "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def operator_view_allowed(request: Request) -> bool:
    hosts = request.headers.getlist("host")
    if len(hosts) != 1:
        return False
    if is_localhost_request(request) and not _LOOPBACK_HOST.fullmatch(hosts[0]):
        return False
    try:
        require_operator_request(request)
    except HTTPException:
        return False

    origin = request.headers.get("origin")
    return (
        request.headers.get("sec-fetch-site") not in {"cross-site", "same-site"}
        and (origin is None or is_same_origin_request(request))
    )


def _activity_allowed(request: Request) -> bool:
    return activity_enabled() and operator_view_allowed(request)


@router.get("/capabilities")
def capabilities(request: Request, response: Response) -> dict[str, bool]:
    response.headers.update(NO_STORE)
    return {"enabled": _activity_allowed(request)}


@router.get("/series")
def series(request: Request, response: Response, period: Period = "7d") -> dict:
    if not _activity_allowed(request):
        raise HTTPException(403, detail="activity_local_access_required", headers=NO_STORE)

    response.headers.update(NO_STORE)
    return load_activity(period)


def load_activity(period: str) -> dict:
    try:
        path = resolve_module_state_path(module_id="smart_home", file_name="activity.sqlite3")
        return activity_data(path, period, activity_timezone_name())
    except (OSError, sqlite3.Error, ValueError, ZoneInfoNotFoundError) as exc:
        logger.warning("Activity data unavailable", exc_info=True)
        raise HTTPException(503, detail="activity_data_unavailable", headers=NO_STORE) from exc
