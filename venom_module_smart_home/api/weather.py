from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from venom_core.core.module_data_policy import ensure_module_mutation_allowed

from ..astronomy import FIRST_DAY, LAST_DAY, astronomy_day
from ..weather_source import WARSAW, collect_weather
from ..weather_store import (
    Period,
    claim_refresh,
    finish_refresh,
    live_window,
    refresh_status,
    weather_data,
    weather_path,
)
from .activity import NO_STORE, operator_view_allowed

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/weather")


def _require_access(request: Request) -> None:
    if not operator_view_allowed(request):
        raise HTTPException(403, detail="weather_local_access_required", headers=NO_STORE)


def _unavailable(exc: Exception) -> HTTPException:
    logger.warning("Weather storage unavailable", exc_info=exc)
    return HTTPException(503, detail="weather_data_unavailable", headers=NO_STORE)


def _refresh(path: Path, started: datetime) -> None:
    try:
        try:
            rows, errors = collect_weather(*live_window(started), archive=False)
        except (OSError, ValueError):
            logger.warning("Weather refresh failed", exc_info=True)
            rows, errors = [], {"collection": "request_failed"}
        finish_refresh(path, started, datetime.now(UTC), rows, errors)
    except (OSError, sqlite3.Error, ValueError):
        logger.warning("Could not save weather refresh", exc_info=True)


@router.get("/capabilities")
def capabilities(request: Request, response: Response) -> dict[str, bool]:
    response.headers.update(NO_STORE)
    return {"enabled": operator_view_allowed(request)}


@router.get("/series")
def series(
    request: Request,
    response: Response,
    period: Period = "7d",
    day: date | None = None,
) -> dict:
    _require_access(request)
    response.headers.update(NO_STORE)
    try:
        return weather_data(weather_path(), period, datetime.now(UTC), day)
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise _unavailable(exc) from exc


@router.get("/astronomy")
def astronomy(request: Request, response: Response, day: date | None = None) -> dict:
    _require_access(request)
    response.headers.update(NO_STORE)
    selected = day or datetime.now(WARSAW).date()
    if not FIRST_DAY <= selected <= LAST_DAY:
        raise HTTPException(422, detail="astronomy_day_out_of_range", headers=NO_STORE)
    try:
        return astronomy_day(weather_path().with_name("de440s.bsp"), selected)
    except (OSError, ValueError) as exc:
        raise HTTPException(503, detail="astronomy_unavailable", headers=NO_STORE) from exc


@router.post("/refresh")
def refresh(request: Request, response: Response, jobs: BackgroundTasks) -> dict[str, str]:
    _require_access(request)
    response.headers.update(NO_STORE)
    try:
        ensure_module_mutation_allowed(module_id="smart_home", operation_name="weather_refresh")
    except PermissionError as exc:
        raise HTTPException(403, detail="mutation_disabled", headers=NO_STORE) from exc

    now = datetime.now(UTC)
    try:
        path = weather_path()
        if claim_refresh(path, now):
            jobs.add_task(_refresh, path, now)
            return {"status": "refreshing"}
        return {"status": refresh_status(path, now)}
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise _unavailable(exc) from exc
