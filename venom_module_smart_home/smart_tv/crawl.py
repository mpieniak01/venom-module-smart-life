"""Incremental PL catalogue traversal, one leased TMDB page at a time."""

import asyncio
import time
from datetime import date, timedelta
from uuid import uuid4

import httpx

from . import jobs
from .cache import CatalogCache
from .store import DAY, database, get, put, save, title_versions, unchanged
from .tmdb import TMDB


def advance(queue, pages):
    kind, start, end, page = queue.pop(0)
    if pages >= 500 and start < end:
        low, high = map(date.fromisoformat, (start, end))
        middle = low + (high - low) // 2
        queue.extend(
            [
                [kind, (middle + timedelta(days=1)).isoformat(), end, 1],
                [kind, start, middle.isoformat(), 1],
            ]
        )
        return False
    if page < min(pages, 500):
        queue.append([kind, start, end, page + 1])
    return True


async def step(path, token):
    now = time.time()
    with database(path, write=True) as db:
        ids = get(db, "subscriptions", [])
        state = get(db, "crawl", {})
        if (
            get(db, "tmdb_blocked", 0) > time.time()
            or get(db, "crawl_paused", False)
            or not ids
            or not get(db, "sync", 0)
            or max(get(db, "busy_until", 0), state.get("next", 0)) > now
        ):
            return
        if not state.get("queue"):
            state = {
                "started": now,
                "pages": 0,
                "queue": [
                    [kind, "1870-01-01", date.today().isoformat(), 1] for kind in ("movie", "tv")
                ],
            }
        lease = uuid4().hex
        state.update(lease=lease, next=now + 600, active=True)
        put(db, "crawl", state)
        cache = CatalogCache(path, get(db, "epoch", 0))
    queue = state["queue"]
    try:
        async with TMDB(token, cache=cache) as client:
            client.interval = 1.0
            keys, pages = await client.catalog_page(ids, *queue[0])
            with database(path) as db:
                versions = title_versions(db, keys)
            titles = []
            withdrawn = set()
            if advance(queue, pages):
                titles = await jobs.hydrate(client, keys, withdrawn=withdrawn)
                state["pages"] += 1
    except asyncio.CancelledError:
        with database(path, write=True) as db:
            prior = get(db, "crawl", {})
            if prior.get("lease") == lease:
                put(db, "crawl", dict(prior, active=False, next=0))
        raise
    except Exception as exc:
        response = exc.response if isinstance(exc, httpx.HTTPStatusError) else None
        retry = response.headers.get("Retry-After", "") if response is not None else ""
        delay = max(900, int(retry)) if retry.isdecimal() and len(retry) < 10 else 900
        with database(path, write=True) as db:
            prior = get(db, "crawl", {})
            if prior.get("lease") == lease:
                put(
                    db,
                    "crawl",
                    dict(
                        prior,
                        active=False,
                        next=time.time() + delay,
                        limited=response is not None and response.status_code == 429,
                        failed=True,
                    ),
                )
        raise
    with database(path, write=True) as db:
        if get(db, "crawl", {}).get("lease") != lease or get(db, "subscriptions") != ids:
            return
        jobs.withdraw_offers(db, [k for k in withdrawn if unchanged(db, versions, k)])
        for title in titles:
            if unchanged(db, versions, title["id"]):
                save(db, title)
        state.update(active=False, limited=False, failed=False)
        state["next"] = time.time() + 15 if queue else max(time.time() + 60, state["started"] + DAY)
        put(db, "crawl", state)
        if queue and state["pages"] % 50 != 1:
            return
        revision = uuid4().hex
        put(db, "revision", revision)
    await asyncio.to_thread(jobs.recalculate, path, revision)
