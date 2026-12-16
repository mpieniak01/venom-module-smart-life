"""Polish TMDB catalog and JustWatch availability. No account synchronization."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import date
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from itertools import zip_longest

import httpx

from .cache import CatalogCache
from .store import CachedTitle, block_tmdb, record_error, record_request

_TYPES = ("movie", "tv")
_KEY = re.compile(r"(movie|tv)-([1-9][0-9]{0,11})")
_POSTER = re.compile(r"/[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp)")


def _summary(raw: dict, kind: str) -> dict:
    original = raw.get("original_title") or raw.get("original_name") or ""
    release = raw.get("release_date") or raw.get("first_air_date") or ""
    path = raw.get("poster_path") or ""
    return {
        "id": f"{kind}-{int(raw['id'])}",
        "title": raw.get("title") or raw.get("name") or original,
        "original_title": original,
        "year": int(release[:4]) if release[:4].isdigit() else None,
        "overview": raw.get("overview") or "",
        "poster": f"https://image.tmdb.org/t/p/w500{path}" if _POSTER.fullmatch(path) else "",
        "vote": raw.get("vote_average") or 0.0,
        "votes": raw.get("vote_count") or 0,
    }


def _names(items: list[dict]) -> list[str]:
    return list(dict.fromkeys(item["name"] for item in items if item.get("name")))


def _cast(members: list[dict]) -> dict:
    """Keep the text keys used by role controls, disambiguating homonyms by TMDB ID."""
    people = {}
    names = {}
    for member in members:
        name = (member.get("name") or "").strip()
        if not name:
            continue
        person_id = member.get("id") or None
        identity = person_id or name.casefold()
        people.setdefault(identity, (name, person_id, []))
        label, _, roles = people[identity]
        names.setdefault(label.casefold(), set()).add(identity)
        character = member.get("character")
        if character and character not in roles:
            roles.append(character)

    cast, ids, characters = [], {}, {}
    for name, person_id, roles in people.values():
        if len(names[name.casefold()]) > 1:
            name += f" [TMDB {person_id}]" if person_id else " [bez ID]"
        cast.append(name)
        if person_id:
            ids[name] = person_id
        if roles:
            characters[name] = " / ".join(roles)
    return {"cast": cast, "cast_ids": ids, "characters": characters}


def _offers(payload: dict, identifier: str) -> list[dict]:
    """An empty market is valid. An incomplete response cannot renew a cached offer."""
    if not isinstance(payload, dict) or str(payload.get("id", identifier)) != identifier:
        raise httpx.DecodingError("invalid_tmdb_providers")
    try:
        market = payload["results"].get("PL", {})
        return [
            {"provider_id": int(item["provider_id"]), "kind": offer}
            for offer in ("flatrate", "free")
            for item in market.get(offer, [])
        ]
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise httpx.DecodingError("invalid_tmdb_providers") from exc


def _metadata(raw: dict, kind: str) -> dict:
    summary = _summary(raw, kind)
    credits = raw.get("credits") or {}
    keywords = raw.get("keywords") or {}
    creators = list(raw.get("created_by", []))
    creators.extend(
        item
        for item in credits.get("crew", [])
        if item.get("job") in {"Director", "Writer", "Screenplay"}
    )
    return {
        **summary,
        "countries": raw.get("origin_country")
        or [country["iso_3166_1"] for country in raw.get("production_countries", [])],
        "language": raw.get("original_language", ""),
        "runtime": raw.get("runtime") or next(iter(raw.get("episode_run_time") or []), None),
        "seasons": raw.get("number_of_seasons"),
        "episodes": raw.get("number_of_episodes"),
        "genres": _names(raw.get("genres", [])),
        "keywords": _names(keywords.get("keywords") or keywords.get("results", [])),
        **_cast(credits.get("cast", [])),
        "creators": _names(creators),
        "imdb_id": raw.get("imdb_id") or (raw.get("external_ids") or {}).get("imdb_id") or "",
        "offers": _offers(raw["watch/providers"], str(raw["id"])),
    }


def _normalized(title: str) -> str:
    return " ".join(re.findall(r"\w+", title.casefold()))


def _match(row: dict, candidates: list[dict]) -> str | None:
    """Title-only imports require a year. Never break ties using popularity."""
    query = _normalized(row["title"])
    if not query or not row.get("year"):
        return None
    scores = {}
    for item in candidates:
        if item["year"] != row["year"]:
            continue
        score = max(
            SequenceMatcher(None, query, _normalized(name)).ratio()
            for name in (item["title"], item["original_title"])
        )
        scores[item["id"]] = score
    if not scores:
        return None
    best = max(scores, key=scores.get)
    if scores[best] < 1 and (row["kind"] == "auto" or len(query) < 14 or scores[best] < 0.95):
        return None
    if any(score >= 0.90 for key, score in scores.items() if key != best):
        return None
    return best


def retry_seconds(value):
    if value.isdecimal() and len(value) <= 9:
        return max(900, int(value))
    try:
        return max(900, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError):
        return 900


class TMDB:
    """Use as an async context manager for a batch to share the HTTP connection pool."""

    def __init__(self, token: str, *, cache: CatalogCache | None = None):
        self.cache = cache
        self._headers = {"Authorization": f"Bearer {token.strip()}"}
        self._client: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()
        self._next_request = 0.0
        self.interval = 0.10
        self.usage_path = cache.path if cache else None

    async def __aenter__(self) -> TMDB:
        self._client = httpx.AsyncClient(timeout=10)
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    async def _get(self, path: str, **params: str | int) -> dict:
        if self._client:
            return await self._fetch(self._client, path, params)
        async with httpx.AsyncClient(timeout=10) as client:
            return await self._fetch(client, path, params)

    async def _fetch(self, client: httpx.AsyncClient, path: str, params: dict) -> dict:
        for attempt in range(3):
            async with self._lock:
                wait = self._next_request - time.monotonic()
                if wait > 5:
                    raise httpx.HTTPError("tmdb_rate_limited")
                await asyncio.sleep(max(0, wait))
                self._next_request = time.monotonic() + self.interval
            if self.usage_path:
                while (delay := await asyncio.to_thread(record_request, self.usage_path)) > 0:
                    if delay > 5:
                        raise httpx.HTTPError("tmdb_rate_limited")
                    await asyncio.sleep(delay)
            try:
                response = await client.get(
                    f"https://api.themoviedb.org/3/{path}",
                    headers=self._headers,
                    params={"language": "pl-PL", **params},
                )
            except httpx.RequestError:
                if self.usage_path:
                    await asyncio.to_thread(record_error, self.usage_path, None)
                raise
            if response.is_error and self.usage_path:
                await asyncio.to_thread(record_error, self.usage_path, response.status_code)
            if response.status_code == 429 and self.usage_path:
                seconds = retry_seconds(response.headers.get("Retry-After", ""))
                await asyncio.to_thread(block_tmdb, self.usage_path, seconds)
                response.raise_for_status()
            if response.status_code == 429 and self.interval < 1:
                retry = response.headers.get("Retry-After", "")
                delay = int(retry) if retry.isdecimal() and len(retry) < 8 else 2**attempt
                self._next_request = max(self._next_request, time.monotonic() + delay)
                if delay <= 5 and attempt < 2:
                    continue
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError as exc:
                raise httpx.DecodingError("invalid_tmdb_response") from exc
            if not isinstance(payload, dict) or (
                path.startswith(("watch/providers/", "search/", "discover/"))
                and not isinstance(payload.get("results"), list)
            ):
                raise httpx.DecodingError("invalid_tmdb_response")
            return payload
        raise AssertionError("unreachable")

    async def catalog_page(self, providers, kind, start, end, page):
        field = "primary_release_date" if kind == "movie" else "first_air_date"
        result = await self._get(
            f"discover/{kind}",
            watch_region="PL",
            with_watch_providers="|".join(map(str, providers)),
            with_watch_monetization_types="flatrate|free",
            include_adult="false",
            page=page,
            sort_by=f"{field}.desc",
            **{f"{field}.gte": start, f"{field}.lte": end},
        )
        return [f"{kind}-{int(t['id'])}" for t in result["results"] if not t.get("adult")], int(
            result["total_pages"]
        )

    async def providers(self) -> list[dict]:
        names = {}
        for kind in _TYPES:
            result = await self._get(f"watch/providers/{kind}", watch_region="PL")
            for item in result["results"]:
                names[int(item["provider_id"])] = item["provider_name"]
        return [
            {"id": key, "name": name}
            for key, name in sorted(names.items(), key=lambda pair: pair[1].casefold())
        ]

    async def discover(self, providers: list[int], new: bool = False, page: int = 1) -> list[dict]:
        if not providers:
            return []
        groups = []
        for kind in _TYPES:
            field = "primary_release_date" if kind == "movie" else "first_air_date"
            result = await self._get(
                f"discover/{kind}",
                watch_region="PL",
                with_watch_providers="|".join(map(str, providers)),
                with_watch_monetization_types="flatrate|free",
                include_adult="false",
                page=page,
                sort_by=f"{field}.desc" if new else "popularity.desc",
                **{f"{field}.lte": date.today().isoformat()},
            )
            groups.append(
                [_summary(item, kind) for item in result["results"] if not item.get("adult")]
            )
        # Preserve both types when a caller hydrates only the top N results.
        return [item for pair in zip_longest(*groups) for item in pair if item]

    async def search(self, query: str) -> list[dict]:
        if self.cache and (items := self.cache.lookup("search", query)) is not None:
            return items
        result = await self._get("search/multi", query=query, include_adult="false")
        items = [
            _summary(item, item["media_type"])
            for item in result["results"]
            if item.get("media_type") in _TYPES and not item.get("adult")
        ]

        if self.cache:
            self.cache.remember("search", query, items)
        return items

    async def details(self, key: str) -> dict:
        match = _KEY.fullmatch(key)
        if not match:
            raise ValueError("invalid_tmdb_id")
        kind, identifier = match.groups()
        if self.cache and (title := self.cache.title(key)) is not None:
            if isinstance(title, CachedTitle):
                return title
            providers = await self._get(f"{kind}/{identifier}/watch/providers")
            title["offers"] = _offers(providers, identifier)
            return title
        raw = await self._get(
            f"{kind}/{identifier}",
            append_to_response="credits,keywords,external_ids,watch/providers",
        )
        if raw.get("adult") or str(raw.get("id")) != identifier:
            raise ValueError("invalid_tmdb_title")
        if (
            not isinstance(raw.get("watch/providers"), dict)
            or "results" not in raw["watch/providers"]
        ):
            raw["watch/providers"] = await self._get(f"{kind}/{identifier}/watch/providers")
        try:
            title = _metadata(raw, kind)
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise httpx.DecodingError("invalid_tmdb_metadata") from exc
        if not title["title"]:
            raise httpx.DecodingError("missing_tmdb_title")
        return title

    async def resolve(self, row: dict) -> dict | None:
        try:
            return await self._resolve(row)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise

    async def _resolve(self, row: dict) -> dict | None:
        kind = row["kind"]
        if kind not in (*_TYPES, "auto"):
            return None
        imdb = row.get("imdb_id")
        if imdb:
            if not re.fullmatch(r"tt[0-9]{7,12}", imdb):
                return None
            keys = self.cache.lookup(kind, imdb) if self.cache else None
            if keys is None:
                result = await self._get(f"find/{imdb}", external_source="imdb_id")
                keys = [
                    f"{media}-{item['id']}"
                    for media in _TYPES
                    if kind in (media, "auto")
                    for item in result.get(f"{media}_results", [])
                    if not item.get("adult")
                ]
                if self.cache:
                    self.cache.remember(kind, imdb, keys)
            if len(keys) != 1:
                return None
            title = await self.details(keys[0])
            return title if title["imdb_id"] == imdb else None
        if not row.get("year") or not row.get("title"):
            return None
        candidates = await self.search(row["title"])
        if kind != "auto":
            candidates = [item for item in candidates if item["id"].startswith(kind + "-")]
        key = _match(row, candidates)
        return await self.details(key) if key else None
