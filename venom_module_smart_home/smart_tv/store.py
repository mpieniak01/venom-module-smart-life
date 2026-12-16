"""One local operator library. A disposable catalogue never owns user actions."""

import json
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DAY = 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS titles(
 id TEXT PRIMARY KEY, data TEXT NOT NULL, refreshed INTEGER NOT NULL, first_seen INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS library(
 id TEXT PRIMARY KEY, rating INTEGER CHECK(rating BETWEEN 1 AND 10),
 watched INTEGER NOT NULL DEFAULT 0, watchlist INTEGER NOT NULL DEFAULT 0,
 watched_date TEXT NOT NULL DEFAULT '', rating_date TEXT NOT NULL DEFAULT '',
 local_rating INTEGER NOT NULL DEFAULT 0, changed INTEGER NOT NULL
);
"""


@contextmanager
def database(path: Path, *, write=False):
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    target = path if write else path.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(target, uri=not write, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        if write:
            db.executescript(SCHEMA)
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db


def get(db, key, default=None):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def put(db, key, value):
    db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(value)))


class CachedTitle(dict):
    """A read-only catalogue hit. Reusing it must never extend its lifetime."""


def today():
    return datetime.now(ZoneInfo("Europe/Warsaw")).replace(
        hour=0, minute=0, second=0, microsecond=0
    )


def block_tmdb(path, seconds):
    with database(path, write=True) as db:
        put(db, "tmdb_blocked", max(get(db, "tmdb_blocked", 0), time.time() + seconds))


def record_request(path):
    with database(path, write=True) as db:
        now = time.time()
        wait = max(get(db, "tmdb_next", 0), get(db, "tmdb_blocked", 0)) - now
        if wait > 0:
            return wait
        put(db, "tmdb_next", now + 0.2)
        day = today().date().isoformat()
        usage = get(db, "tmdb_usage", {})
        usage[day] = usage.get(day, 0) + 1
        put(db, "tmdb_usage", dict(sorted(usage.items())[-30:]))
        return 0


def record_error(path, status):
    with database(path, write=True) as db:
        day = today().date().isoformat()
        errors = get(db, "tmdb_errors", {})
        counts = errors.setdefault(day, {"errors": 0, "limited": 0})
        counts["errors"] += 1
        counts["limited"] += int(status == 429)
        put(db, "tmdb_errors", dict(sorted(errors.items())[-30:]))


def usage_history(day, db=None):
    usage = get(db, "tmdb_usage", {}) if db else {}
    errors = get(db, "tmdb_errors", {}) if db else {}
    start = day - timedelta(days=29)
    history = {}
    for i in range(30):
        key = (start + timedelta(days=i)).date().isoformat()
        history[key] = dict(date=key, requests=usage.get(key, 0), added=0, errors=0, limited=0)
        history[key].update(errors.get(key, {}))
    if db:
        # Warsaw midnight is always on a UTC hour boundary, also across DST changes.
        for hour, count in db.execute(
            """SELECT first_seen / 3600, count(*) FROM titles WHERE first_seen>=?
               AND first_seen<? GROUP BY 1""",
            (start.timestamp(), (day + timedelta(days=1)).timestamp()),
        ):
            key = datetime.fromtimestamp(hour * 3600, day.tzinfo).date().isoformat()
            history[key]["added"] += count
    return list(history.values())


def statistics(path):
    if not path.exists():
        return dict(
            total=0,
            movies=0,
            series=0,
            added=0,
            requests=0,
            paused=False,
            status="idle",
            pages=0,
            history=usage_history(today()),
        )
    with database(path) as db:
        day = today()
        history = usage_history(day, db)
        total, movies = db.execute(
            """SELECT count(*), count(*) FILTER(WHERE id LIKE 'movie-%') FROM titles"""
        ).fetchone()
        state = get(db, "crawl", {})
        paused = get(db, "crawl_paused", False)
        waiting = state.get("next", 0) > time.time()
        if paused:
            status = "stopping" if state.get("active") and waiting else "paused"
        elif not get(db, "subscriptions", []):
            status = "idle"
        elif get(db, "tmdb_blocked", 0) > time.time():
            status = "limited"
        elif waiting and state.get("failed"):
            status = "limited" if state.get("limited") else "retry"
        elif waiting and not state.get("queue"):
            status = "complete"
        elif waiting and state.get("active"):
            status = "running"
        else:
            status = "waiting"
        return dict(
            total=total,
            movies=movies,
            series=total - movies,
            added=history[-1]["added"],
            requests=history[-1]["requests"],
            history=history,
            paused=paused,
            status=status,
            pages=state.get("pages", 0),
        )


def _version(db, key):
    return db.execute("SELECT refreshed,data FROM titles WHERE id=?", (key,)).fetchone()


def title_versions(db, keys):
    """Snapshot only the page being hydrated. Same-second writes may differ in data."""
    return {key: _version(db, key) for key in keys}


def unchanged(db, versions, key):
    return key in versions and versions[key] == _version(db, key)


def save(db, title):
    if isinstance(title, CachedTitle):
        return
    now = int(time.time())
    if "metadata_at" in title:
        # Offer-only lookups carry a copy of metadata that may have changed in flight.
        row = _version(db, title["id"])
        if row is None:
            return
        current = json.loads(row["data"])
        current.setdefault("metadata_at", row["refreshed"])
        title = dict(current, offers=title["offers"])
    db.execute(
        """INSERT INTO titles VALUES(?,?,?,?) ON CONFLICT(id)
        DO UPDATE SET data=excluded.data, refreshed=excluded.refreshed""",
        (title["id"], json.dumps(title), now, now),
    )


def update(db, key, fields, *, imported=False):
    if not db.execute("SELECT 1 FROM titles WHERE id=?", (key,)).fetchone():
        raise KeyError(key)
    old = db.execute("SELECT * FROM library WHERE id=?", (key,)).fetchone()
    data = (
        dict(old)
        if old
        else dict(
            rating=None, watched=0, watchlist=0, watched_date="", local_rating=0, rating_date=""
        )
    )
    date = fields.get("date", "") if imported else datetime.now(UTC).date().isoformat()
    if "rating" in fields and (
        not imported
        or (
            fields["rating"] is not None
            and not data["local_rating"]
            and (not data["rating_date"] or date >= data["rating_date"])
        )
    ):
        data.update(rating=fields["rating"], local_rating=int(not imported), rating_date=date)
    if imported:
        if fields["watchlist"]:
            data["watchlist"] = True
        else:
            data.update(watched=True, watched_date=max(data["watched_date"], date))
    else:
        if "watched" in fields:
            data.update(watched=fields["watched"], watched_date=date if fields["watched"] else "")
        if "watchlist" in fields:
            data["watchlist"] = fields["watchlist"]
    data.update(id=key, changed=time.time_ns())
    db.execute(
        """INSERT OR REPLACE INTO library VALUES(:id,:rating,:watched,:watchlist,
                :watched_date,:rating_date,:local_rating,:changed)""",
        data,
    )


def rate_role(db, key, actor, rating):
    row = db.execute("SELECT data FROM titles WHERE id=?", (key,)).fetchone()
    if not row:
        raise KeyError(key)
    title = json.loads(row["data"])
    roles = get(db, "roles", {})
    current = roles.setdefault(key, {})
    if actor not in current and actor not in title.get("cast", []):
        raise KeyError(actor)
    if rating is None:
        current.pop(actor, None)
        if not current:
            roles.pop(key)
    else:
        previous = current.get(actor, {})
        character = title.get("characters", {}).get(actor, "")
        current[actor] = {"character": character, **previous, "rating": rating, "local": True}
        if person_id := title.get("cast_ids", {}).get(actor):
            current[actor]["tmdb_person_id"] = person_id
        update(db, key, {})
    put(db, "roles", roles)
    return current


def library(db, *, summary=False, before=None):
    providers = set(get(db, "subscriptions", []))
    cutoff = time.time() - 2 * DAY
    query = """SELECT t.rowid AS cursor,t.*,l.rating,l.watched,l.watchlist,l.watched_date
      FROM titles t
      LEFT JOIN library l USING(id) """
    if summary:
        picks = [key for name in ("recommendations", "new") for key, _ in get(db, name, [])]
        rows = db.execute(
            query
            + """WHERE t.id IN (SELECT id FROM library)
          OR t.id IN (SELECT value FROM json_each(?)) ORDER BY l.changed DESC,t.id""",
            (json.dumps(picks),),
        )
    elif before is not None:
        rows = db.execute(
            query + "WHERE t.rowid < ? AND t.refreshed >= ? ORDER BY t.rowid DESC", (before, cutoff)
        )
    else:
        rows = db.execute(query + "ORDER BY l.changed DESC,t.first_seen DESC,t.id")
    roles = get(db, "roles", {})
    for row in rows:
        item = json.loads(row["data"])
        offers = [
            {k: v for k, v in offer.items() if k != "link"}
            for offer in item["offers"]
            if offer["provider_id"] in providers
            and offer["kind"] in {"flatrate", "free"}
            and row["refreshed"] >= cutoff
        ]
        title = dict(
            item,
            offers=offers,
            available=bool(offers),
            watched=bool(row["watched"]),
            watchlist=bool(row["watchlist"]),
            rating=row["rating"],
            roles=roles.get(row["id"], {}),
            watched_date=row["watched_date"] or "",
        )

        if before is not None:
            yield row["cursor"], title
        else:
            yield title


def catalog_page(db, before=2**63 - 1):
    items = []
    cursor = None
    for rowid, title in library(db, before=before):
        if not title["available"]:
            continue
        if len(items) == 18:
            return dict(catalog=items, cursor=cursor)
        items.append(title)
        cursor = rowid
    return dict(catalog=items, cursor=None)


def snapshot(path, *, summary=False):
    if not path.exists():
        return dict(
            providers=[],
            subscriptions=[],
            catalog=[],
            history=[],
            watchlist=[],
            recommendations=[],
            new=[],
            stale=True,
            updating=False,
        )
    with database(path) as db:
        items = {t["id"]: t for t in library(db, summary=summary)}

        def picks(name):
            result = []
            for key, reason in get(db, name, []):
                t = items.get(key)
                if (
                    t
                    and t["available"]
                    and not t["watched"]
                    and t["rating"] is None
                    and not t["roles"]
                ):
                    result.append(dict(t, reason=reason))
            return result

        history = [
            t for t in items.values() if t["watched"] or t["rating"] is not None or t["roles"]
        ]
        return dict(
            providers=get(db, "providers", []),
            subscriptions=get(db, "subscriptions", []),
            **(
                catalog_page(db)
                if summary
                else dict(catalog=[t for t in items.values() if t["available"]])
            ),
            history=sorted(history, key=lambda t: t["watched_date"], reverse=True),
            watchlist=[t for t in items.values() if t["watchlist"]],
            recommendations=picks("recommendations"),
            new=picks("new"),
            paused=get(db, "crawl_paused", False),
            stale=get(db, "sync_failed", False) or time.time() - get(db, "sync", 0) > DAY,
            updating=get(db, "busy_until", 0) > time.time()
            or get(db, "ranking_until", 0) > time.time(),
            import_result=get(db, "import_result"),
        )


def export(path):
    if not path.exists():
        return {"subscriptions": [], "library": []}
    with database(path) as db:
        roles = get(db, "roles", {})
        entries = []
        for row in db.execute("SELECT l.*,t.data FROM library l JOIN titles t USING(id)"):
            entry = dict(row)
            title = json.loads(entry.pop("data"))
            if entry["id"] in roles:
                entry["roles"] = roles[entry["id"]]
            entries.append(dict(entry, title=title["title"], imdb_id=title.get("imdb_id")))
        return {"subscriptions": get(db, "subscriptions", []), "library": entries}
