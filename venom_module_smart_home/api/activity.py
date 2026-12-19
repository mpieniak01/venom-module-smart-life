from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Request, Response
from venom_core.api.transport_access import is_localhost_request, require_operator_request
from venom_core.core.module_data_policy import resolve_module_state_path

from ..activity_phone import METRICS
from ..activity_pilot import registry
from ..activity_store import activity_data, activity_etag, activity_timezone_name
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
    return request.headers.get("sec-fetch-site") not in {"cross-site", "same-site"} and (
        origin is None or is_same_origin_request(request)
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
    return load_activity(period, response, request.headers.get("if-none-match"))


def _phone_status(path: Path) -> dict | None:
    try:
        with path.with_name("heart-rate-status.json").open(encoding="utf-8-sig") as file:
            item = json.loads(file.read(16384))
        stamp = datetime.fromisoformat(item["time"])
        if stamp.tzinfo is None or item["state"] not in ("ok", "offline", "error"):
            return None
        if item["transport"] not in ("wifi", "usb"):
            return None
        result = dict(time=stamp.isoformat(), state=item["state"], transport=item["transport"])
        if item["state"] == "ok":
            for key in ("samples", "added", "conflicts"):
                value = item["counts"][key]
                if type(value) is not int or value < 0:
                    return None
                result[key] = value
            for key in ("pilot", "inbox"):
                if item["counts"].get(key) in ("ok", "partial", "error", "idle"):
                    result[key] = item["counts"][key]
            if "metrics" in item["counts"]:
                metrics = {}
                for name in METRICS:
                    row = item["counts"]["metrics"][name]
                    values = {
                        k: row[k]
                        for k in (
                            "samples",
                            "added",
                            "conflicts",
                            "invalid",
                            "reference",
                            "overlap",
                        )
                    }
                    if any(type(n) is not int or n < 0 for n in values.values()):
                        return None
                    latest = row["latest"]
                    if latest is not None:
                        latest = datetime.fromisoformat(latest).isoformat()
                    metrics[name] = dict(**values, latest=latest)
                result["metrics"] = metrics
        return result
    except (OSError, ValueError, TypeError, KeyError):
        return None


def load_activity(
    period: str, response: Response | None = None, validator: str | None = None
) -> dict:
    try:
        path = resolve_module_state_path(module_id="smart_home", file_name="activity.sqlite3")
        timezone = activity_timezone_name()
        if response is None:
            return activity_data(path, period, timezone)
        now = datetime.now(UTC)
        phone = _phone_status(path)
        try:
            readers = registry(path)
        except (ValueError, KeyError, TypeError, sqlite3.Error):
            readers = {}
        if tag := activity_etag(path, period, timezone, now):
            if readers or phone:
                digest = hashlib.sha256((tag + json.dumps([phone, readers])).encode()).hexdigest()
                tag = f'"{digest}"'
            response.headers["ETag"] = tag
            if validator == tag:
                response.status_code = 304
                return {}
        data = activity_data(path, period, timezone, now)
        if readers:
            data = {**data, "readers": readers}
        return {**data, "phone_sync": phone} if phone else data
    except (OSError, sqlite3.Error, ValueError, ZoneInfoNotFoundError) as exc:
        logger.warning("Activity data unavailable", exc_info=True)
        raise HTTPException(503, detail="activity_data_unavailable", headers=NO_STORE) from exc
