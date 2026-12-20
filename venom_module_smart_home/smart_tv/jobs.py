"""Refresh in bounded batches. Never hold a SQLite transaction while waiting on HTTP."""

import asyncio
import json
import logging
import time
from uuid import uuid4

import httpx
from fastapi import HTTPException

from . import engine, streaming
from .cache import CatalogCache
from .store import (
    DAY,
    CachedTitle,
    database,
    get,
    library,
    put,
    save,
    title_versions,
    unchanged,
    update,
)
from .tmdb import TMDB

log = logging.getLogger(__name__)
PICK_COUNT = 6


def queue_rank(db, path, tasks):
    revision = uuid4().hex
    put(db, "revision", revision)
    put(db, "ranking_until", time.time() + 300)
    tasks.add_task(recalculate, path, revision)


def recalculate(path, revision):
    try:
        with database(path) as db:
            if get(db, "revision") != revision:
                return
            items = list(library(db))
            fresh = set(get(db, "premieres", []))
        picks = engine.rank(items, limit=PICK_COUNT)
        new = engine.rank(
            [dict(t, available=t["available"] and t["id"] in fresh) for t in items],
            limit=PICK_COUNT,
        )
        with database(path, write=True) as db:
            if get(db, "revision") == revision:
                for key, rows in [("recommendations", picks), ("new", new)]:
                    put(db, key, [(t["id"], t["reason"]) for t in rows])
    finally:
        with database(path, write=True) as db:
            if get(db, "revision") == revision:
                put(db, "ranking_until", 0)


def claim(path, rows, *, scheduled=False):
    job = uuid4().hex
    with database(path, write=True) as db:
        if rows is None and time.time() - get(db, "sync", 0) < DAY:
            return None
        if scheduled and (
            get(db, "tmdb_blocked", 0) > time.time()
            or get(db, "crawl_paused", False)
            or get(db, "sync_retry", 0) > time.time()
            or not get(db, "subscriptions", [])
            or get(db, "busy_until", 0) > time.time()
        ):
            return None
        if get(db, "busy_until", 0) > time.time():
            raise HTTPException(409, "smart_tv_busy")
        put(db, "job", job)
        put(db, "busy_until", time.time() + 300)
        if rows:
            put(db, "import_result", dict(total=len(rows), matched=0, unmatched=[], failed=False))
    return job


class _LeaseLost(Exception):
    """The job was superseded or its profile was removed."""


def _renew(path, job):
    with database(path, write=True) as db:
        if get(db, "job") != job:
            raise _LeaseLost
        put(db, "busy_until", time.time() + 300)


async def hydrate(client, ids, *, withdrawn=None, progress=None):
    """Skip individual incomplete results without treating a data gap as removal."""
    output = []
    error = None
    for index, key in enumerate(dict.fromkeys(ids)):
        if progress and index % 5 == 0:
            progress()
        try:
            output.append(await client.details(key))
            continue
        except httpx.DecodingError as exc:
            error = exc
            log.warning("Incomplete TMDB title response for %s", key)
            continue
        except ValueError as exc:
            if str(exc) != "invalid_tmdb_title":
                raise
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
        if withdrawn is not None:
            withdrawn.add(key)
    if error and not output and not withdrawn:
        raise error
    return output


def withdraw_offers(db, keys):
    db.executemany(
        "UPDATE titles SET data=json_set(data,'$.offers',json('[]')) WHERE id=?",
        ((key,) for key in keys),
    )


async def refresh(client, path, job):
    started = int(time.time())
    with database(path) as db:
        providers = get(db, "providers", [])
        providers_at = get(db, "providers_at", get(db, "sync", 0))
        ids = get(db, "subscriptions", [])
        previous = {
            key: {
                o["provider_id"]
                for o in json.loads(raw or "[]")
                if o["kind"] in {"flatrate", "free"}
            }
            for key, raw in db.execute("SELECT id,json_extract(data,'$.offers') FROM titles")
        }
        last = get(db, "changes_since", get(db, "sync", 0))
        since = max(last or started - DAY, started - 30 * DAY)
        additions = {k: v for k, v in get(db, "additions", {}).items() if v > started - 7 * DAY}
        seen = {
            key
            for (key,) in db.execute("SELECT id FROM library WHERE watched=1 OR rating IS NOT NULL")
        }
        # Revisit the oldest saved offers first, with a bounded request budget.
        revisit = [
            r[0]
            for r in db.execute(
                """SELECT t.id FROM titles t JOIN library l
          USING(id) WHERE l.watchlist=1 AND t.refreshed<? ORDER BY t.refreshed LIMIT 10""",
                (time.time() - DAY,),
            )
        ]
    if not providers or started - providers_at >= 7 * DAY:
        providers = await client.providers()
        providers_at = started
    _renew(path, job)
    popular = await client.discover(ids)
    # Search deeper for users who have already seen the popular first page.
    for page in range(2, 6):
        if not popular or len([t for t in popular if t["id"] not in seen]) >= 20:
            break
        _renew(path, job)
        more = await client.discover(ids, page=page)
        if not more:
            break
        popular.extend(more)
    popular = [t for t in popular if t["id"] not in seen][:40]
    _renew(path, job)
    recent = await client.discover(ids, new=True)
    try:
        changed, added = await streaming.changes(ids, since, previous)
        checkpoint = started
    except streaming.IncompleteFeed as exc:
        changed, added = exc.pending, exc.new
        checkpoint = since
        log.warning("Incomplete Smart TV feed, preserving the previous checkpoint")
    requested = [t["id"] for t in popular + recent[:20]] + (revisit if ids else []) + changed
    client.cache.changed.update(changed)
    missing = set()
    with database(path) as db:
        versions = title_versions(db, requested)
    titles = await hydrate(client, requested, withdrawn=missing, progress=lambda: _renew(path, job))
    if ids:
        _renew(path, job)
        await streaming.supplement(
            [
                t
                for t in titles
                if not isinstance(t, CachedTitle)
                and any(x["provider_id"] in ids for x in t["offers"])
            ][:10]
        )
    with database(path, write=True) as db:
        if get(db, "job") != job:
            return
        if ids != get(db, "subscriptions", []):
            return
        put(db, "providers", providers)
        put(db, "providers_at", providers_at)
        missing = {key for key in missing if unchanged(db, versions, key)}
        titles = [t for t in titles if unchanged(db, versions, t["id"])]
        withdraw_offers(db, missing)
        for key in missing:
            additions.pop(key, None)
        premieres = {t["id"] for t in recent}
        # Only a previously known title gaining a provider is a catalogue addition.
        # Avoid promoting the entire first sync as new.
        for t in titles:
            before = previous.get(t["id"])
            current = {
                o["provider_id"]
                for o in t["offers"]
                if o["provider_id"] in ids and o["kind"] in {"free", "flatrate"}
            }
            if not current:
                additions.pop(t["id"], None)
            elif t["id"] in added or (before is not None and current - before):
                additions[t["id"]] = started
        put(db, "additions", additions)
        premieres.update(additions)
        put(db, "premieres", sorted(premieres))
        put(db, "changes_since", checkpoint)
        put(db, "sync", started)
        put(db, "sync_failed", False)
        put(db, "sync_retry", 0)
        for t in titles:
            save(db, t)
        db.execute(
            """DELETE FROM titles WHERE refreshed<? AND
          NOT EXISTS (SELECT 1 FROM library WHERE library.id=titles.id)""",
            (time.time() - 2 * DAY,),
        )


async def ingest(client, path, job, rows):
    for start in range(0, len(rows), 10):
        with database(path) as db:
            if get(db, "job") != job:
                return
        batch = [(row, await client.resolve(row)) for row in rows[start : start + 10]]
        with database(path, write=True) as db:
            if get(db, "job") != job:
                return
            result = get(db, "import_result")
            for row, t in batch:
                if t is None:
                    result["unmatched"].append(row["title"] or row["imdb_id"])
                else:
                    save(db, t)
                    update(db, t["id"], row, imported=True)
                    result["matched"] += 1
            put(db, "import_result", result)
            put(db, "busy_until", time.time() + 300)


async def run(path, token, job, rows=None):
    # Cleanup must also cover interrupted imports and failed SQLite commits.
    failed = True
    try:
        with database(path) as db:
            if get(db, "job") != job:
                return
            cache = CatalogCache(path, get(db, "epoch", 0))
        async with TMDB(token, cache=cache) as client:
            if rows:
                await ingest(client, path, job, rows)
            else:
                await refresh(client, path, job)
        failed = False
    except _LeaseLost:
        return
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
        log.warning("Smart TV update failed (%s)", type(exc).__name__)
    finally:
        with database(path, write=True) as db:
            if get(db, "job") != job:
                revision = None
            else:
                if failed:
                    if rows:
                        result = get(db, "import_result")
                        if result["matched"] + len(result["unmatched"]) < result["total"]:
                            put(db, "import_result", dict(result, failed=True))
                    else:
                        put(db, "sync_failed", True)
                        put(db, "sync_retry", time.time() + 3600)
                put(db, "busy_until", 0)
                revision = uuid4().hex
                put(db, "revision", revision)
                put(db, "ranking_until", time.time() + 300)
        if revision:
            await asyncio.to_thread(recalculate, path, revision)
