"""Private Smart TV routes mounted under the existing operator + mutation guards."""

import asyncio
import logging
import os
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from venom_core.core.module_data_policy import (
    ensure_module_mutation_allowed,
    resolve_module_state_path,
)

from ..smart_tv import crawl, engine, jobs, playback, store, streaming
from ..smart_tv.cache import CatalogCache
from ..smart_tv.importers import parse_csv
from ..smart_tv.tmdb import TMDB
from .activity import NO_STORE, operator_view_allowed


def private(request: Request, response: Response):
    response.headers.update(NO_STORE)
    if not operator_view_allowed(request):
        raise HTTPException(403, "smart_tv_local_access_required", headers=NO_STORE)


router = APIRouter(prefix="/smart-tv", dependencies=[Depends(private)])
Provider = Annotated[int, Field(gt=0, strict=True)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Platforms(Input):
    ids: list[Provider] = Field(max_length=100)


class RoleChange(Input):
    actor: str = Field(min_length=1, max_length=250)
    rating: int | None = Field(ge=1, le=10)


class ImportedRole(Input):
    tmdb_key: str = Field(pattern=r"^(movie|tv)-[0-9]{1,12}$")
    imdb_id: str = Field(pattern=r"^(tt[0-9]{7,12})?$")
    filmweb_person_id: str = Field(pattern=r"^[0-9]{1,12}$")
    filmweb_title_id: str = Field(pattern=r"^[0-9]{1,12}$")
    person: str = Field(min_length=1, max_length=250)
    character: str = Field(max_length=1000)
    role_rating: int = Field(ge=1, le=10)


class Change(Input):
    watched: bool | None = None
    watchlist: bool | None = None
    rating: int | None = Field(default=None, ge=1, le=10)

    @model_validator(mode="after")
    def check_fields(self):
        if not self.model_fields_set or any(
            getattr(self, f) is None for f in self.model_fields_set - {"rating"}
        ):
            raise ValueError("invalid_change")
        return self


class ImportFile(Input):
    content: str = Field(max_length=4 * 1024 * 1024)
    kind: Literal["auto", "movie", "tv"] = "auto"
    watchlist: bool = False


class Search(Input):
    q: str = Field(min_length=1, max_length=150)


class Context(Input):
    context: str = Field(max_length=300)


class Play(Input):
    id: str = Field(pattern=r"^(movie|tv)-[0-9]{1,12}$")
    device_id: str = Field(pattern=r"^media_player\.[a-z0-9_]+$")
    provider_id: Provider
    scene: bool = False


def path():
    return resolve_module_state_path(module_id="smart_home", file_name="smart_tv.sqlite3")


def token():
    value = os.getenv("TMDB_READ_TOKEN", "").strip()
    if not value:
        raise HTTPException(503, "tmdb_not_configured")
    return value


async def monitor():
    """Refresh even when the panel is closed. No push, device control or new profile."""
    key = os.getenv("TMDB_READ_TOKEN", "").strip()
    if not key:
        return
    while True:
        try:
            ensure_module_mutation_allowed(
                module_id="smart_home", operation_name="smart_tv_refresh"
            )
            target = path()
            if target.is_file():
                claim = asyncio.create_task(
                    asyncio.to_thread(jobs.claim, target, None, scheduled=True)
                )
                try:
                    job = await asyncio.shield(claim)
                except asyncio.CancelledError:
                    # Cancellation cannot stop a SQLite transaction in a worker thread.
                    job = await claim
                    if job:
                        with store.database(target, write=True) as db:
                            if store.get(db, "job") == job:
                                store.put(db, "busy_until", 0)
                                store.put(db, "job", None)
                    raise
                if job:
                    await jobs.run(target, key, job)
                else:
                    await crawl.step(target, key)
        except PermissionError:
            return
        except Exception as exc:
            logging.getLogger(__name__).warning("Smart TV refresh skipped (%s)", type(exc).__name__)
        await asyncio.sleep(15)


@router.get("/capabilities")
def capabilities():
    return {"enabled": True}


class DownloadControl(Input):
    paused: bool


@router.get("/downloads")
def downloads():
    return store.statistics(path())


@router.put("/downloads")
def control(data: DownloadControl):
    target = path()
    with store.database(target, write=True) as db:
        store.put(db, "crawl_paused", data.paused)
    return store.statistics(target)


@router.get("/state")
def state(compact: bool = False):
    return dict(
        store.snapshot(path(), summary=compact),
        configured=bool(os.getenv("TMDB_READ_TOKEN", "").strip()),
        scene_available=bool(os.getenv("SMART_TV_CINEMA_SCENE")),
    )


@router.get("/catalog")
def catalog(before: Annotated[int, Query(gt=0, lt=2**63)]):
    target = path()
    if not target.is_file():
        return dict(catalog=[], cursor=None)
    with store.database(target) as db:
        return store.catalog_page(db, before)


@router.put("/subscriptions")
def subscriptions(data: Platforms, tasks: BackgroundTasks):
    target = path()
    with store.database(target, write=True) as db:
        if set(data.ids) - {p["id"] for p in store.get(db, "providers", [])}:
            raise HTTPException(422, "unknown_provider")
        if set(data.ids) == set(store.get(db, "subscriptions", [])):
            return {"ok": True}
        store.put(db, "providers_at", store.get(db, "providers_at", store.get(db, "sync", 0)))
        store.put(db, "subscriptions", list(dict.fromkeys(data.ids)))
        store.put(db, "sync", 0)
        store.put(db, "changes_since", 0)
        store.put(db, "sync_failed", False)
        store.put(db, "sync_retry", 0)
        store.put(db, "crawl", {})
        jobs.queue_rank(db, target, tasks)
    return {"ok": True}


@router.post("/roles/import")
def import_roles(
    rows: Annotated[list[ImportedRole], Field(min_length=1, max_length=5000)],
    tasks: BackgroundTasks,
):
    target = path()
    with store.database(target, write=True) as db:
        roles = store.get(db, "roles", {})
        existing = {
            t["id"]: t
            for t in store.library(db, summary=True)
            if t["watched"] or t["rating"] is not None
        }
        added = 0
        for row in rows:
            title = existing.get(row.tmdb_key)
            if not title or (row.imdb_id and title.get("imdb_id") != row.imdb_id):
                raise HTTPException(422, "role_title_mismatch")
            current = roles.setdefault(row.tmdb_key, {})
            if row.person in current:
                continue
            current[row.person] = {
                "character": row.character,
                "rating": row.role_rating,
                "filmweb_person_id": row.filmweb_person_id,
                "filmweb_title_id": row.filmweb_title_id,
            }
            added += 1
        if added:
            store.put(db, "roles", roles)
            jobs.queue_rank(db, target, tasks)
    return {"added": added}


@router.patch("/titles/{key}/role")
def edit_role(key: str, data: RoleChange, tasks: BackgroundTasks):
    target = path()
    with store.database(target, write=True) as db:
        try:
            roles = store.rate_role(db, key, data.actor, data.rating)
        except KeyError as exc:
            raise HTTPException(404, "role_missing") from exc
        jobs.queue_rank(db, target, tasks)
    return {"roles": roles}


@router.patch("/titles/{key}")
def edit(key: str, data: Change, tasks: BackgroundTasks):
    target = path()
    with store.database(target, write=True) as db:
        try:
            store.update(db, key, data.model_dump(exclude_unset=True))
        except KeyError as exc:
            raise HTTPException(404, "title_missing") from exc
        jobs.queue_rank(db, target, tasks)
    return {"ok": True}


def start(tasks, rows=None):
    target = path()
    api_key = token()
    job = jobs.claim(target, rows)
    if job is None:
        return {"updating": False, "cached": True}
    tasks.add_task(jobs.run, target, api_key, job, rows)
    return {"updating": True}


@router.post("/sync", status_code=202)
def sync(tasks: BackgroundTasks):
    return start(tasks)


@router.post("/import", status_code=202)
def upload(data: ImportFile, tasks: BackgroundTasks):
    try:
        rows = parse_csv(data.content.encode(), data.kind, data.watchlist)
    except ValueError as exc:
        raise HTTPException(422, "invalid_csv") from exc
    return start(tasks, rows)


@router.post("/search")
async def search(data: Search, tasks: BackgroundTasks):
    target = path()
    def matches(t):
        return data.q.casefold() in (t["title"] + " " + t.get("original_title", "")).casefold()

    if not os.getenv("TMDB_READ_TOKEN"):
        return [t for t in store.snapshot(target)["catalog"] if matches(t)]
    with store.database(target, write=True) as db:
        epoch = store.get(db, "epoch", 0)
    withdrawn = set()
    try:
        async with TMDB(token(), cache=CatalogCache(target, epoch)) as client:
            keys = [r["id"] for r in await client.search(data.q)]
            with store.database(target) as db:
                versions = store.title_versions(db, keys)
            titles = await jobs.hydrate(client, keys, withdrawn=withdrawn)
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        with store.database(target) as db:
            if epoch != store.get(db, "epoch", 0):
                return []
            local = [t for t in store.library(db) if t["available"] and matches(t)
                     and t["id"] not in withdrawn]
        if local:
            return local
        raise HTTPException(502, "tmdb_search_failed") from exc
    with store.database(target, write=True) as db:
        if epoch != store.get(db, "epoch", 0):
            return []
        removed = [key for key in withdrawn if store.unchanged(db, versions, key)]
        jobs.withdraw_offers(db, removed)
        fresh = [t for t in titles if not isinstance(t, store.CachedTitle)
                 and store.unchanged(db, versions, t["id"])]
        if fresh or removed:
            for t in fresh:
                store.save(db, t)
            jobs.queue_rank(db, target, tasks)
        catalog = {t["id"]: t for t in store.library(db) if t["available"]}
    local = [t for t in catalog.values() if matches(t)]
    return [
        catalog[key] for key in dict.fromkeys(t["id"] for t in titles + local) if key in catalog
    ]


@router.post("/recommendations")
def recommendations(data: Context):
    target = path()
    if not target.exists():
        return []
    with store.database(target) as db:
        titles = list(store.library(db))
    return engine.rank(titles, context=data.context)


@router.get("/export")
def export_library():
    return store.export(path())


@router.delete("/profile")
def clear():
    with store.database(path(), write=True) as db:
        epoch = store.get(db, "epoch", 0) + 1
        db.execute("DELETE FROM library")
        db.execute("DELETE FROM titles")
        db.execute("DELETE FROM meta WHERE key NOT IN ('tmdb_blocked','tmdb_next')")
        store.put(db, "epoch", epoch)
    engine.clear_cache()
    return {"ok": True}


def active_provider(db, data):
    if data.provider_id in store.get(db, "subscriptions", []):
        for provider in store.get(db, "providers", []):
            if data.provider_id == provider["id"]:
                return provider["name"]
    raise HTTPException(409, "inactive_provider")


@router.post("/play")
async def play(data: Play):
    target = path()
    with store.database(target, write=True) as db:
        active_provider(db, data)
        epoch = store.get(db, "epoch", 0)
        if not db.execute("SELECT 1 FROM titles WHERE id=?", (data.id,)).fetchone():
            raise HTTPException(404, "title_missing")
    try:
        client = TMDB(token())
        client.usage_path = target
        title = await client.details(data.id)
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(502, "tmdb_check_failed") from exc
    await streaming.supplement([title])
    with store.database(target, write=True) as db:
        if epoch != store.get(db, "epoch", 0):
            raise HTTPException(409, "profile_changed")
        name = active_provider(db, data)
        store.save(db, title)
    offer = next(
        (
            o
            for o in title["offers"]
            if o["provider_id"] == data.provider_id and o["kind"] in {"flatrate", "free"}
        ),
        None,
    )
    if not offer:
        raise HTTPException(409, "title_unavailable")
    return await playback.launch(
        data.device_id, data.provider_id, name, offer.get("link", ""), data.scene
    )
