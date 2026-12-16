"""Persistent TMDB lookups scoped to the current local profile."""

import hashlib
import json
import time

from .store import DAY, CachedTitle, database, get, put

MAX_QUERIES = 512


class CatalogCache:
    def __init__(self, path, epoch):
        self.path = path
        self.epoch = epoch
        self.changed = set()

    def title(self, key):
        """Return a read-only hit or reusable metadata with expired offers removed."""
        if key in self.changed:
            return None
        now = time.time()
        with database(self.path) as db:
            if get(db, "epoch", 0) != self.epoch:
                return None
            row = db.execute(
                "SELECT data,refreshed FROM titles WHERE id=? AND refreshed>?",
                (key, now - 7 * DAY),
            ).fetchone()
        if row is None:
            return None
        item = json.loads(row["data"])
        # Before the first offer-only refresh, refreshed is the last full details request.
        # This lets existing installations reuse the catalogue without a migration.
        metadata_at = item.get("metadata_at", row["refreshed"])
        if (
            metadata_at <= now - 7 * DAY
            or not item.get("title")
            or item.get("id") != key
            or "genres" not in item
        ):
            return None
        if row["refreshed"] > now - DAY and isinstance(item.get("offers"), list):
            return CachedTitle(item)
        item.pop("offers", None)
        item["metadata_at"] = metadata_at
        return item

    @staticmethod
    def _key(kind, query):
        normalized = " ".join(query.casefold().split())
        return "lookup:" + hashlib.sha256(f"{kind}:{normalized}".encode()).hexdigest()

    def lookup(self, kind, query):
        with database(self.path) as db:
            entry = get(db, self._key(kind, query))
            if entry and entry["expires"] > time.time():
                return entry["items"]
        return None

    def remember(self, kind, query, items):
        with database(self.path, write=True) as db:
            if get(db, "epoch", 0) != self.epoch:
                return
            now = time.time()
            put(db, self._key(kind, query), {"expires": now + DAY, "items": items})
            db.execute(
                """DELETE FROM meta WHERE key GLOB 'lookup:*' AND
                   (json_extract(value, '$.expires') <= ? OR rowid IN (
                       SELECT rowid FROM meta WHERE key GLOB 'lookup:*'
                       ORDER BY rowid DESC LIMIT -1 OFFSET ?
                   ))""",
                (now, MAX_QUERIES),
            )
