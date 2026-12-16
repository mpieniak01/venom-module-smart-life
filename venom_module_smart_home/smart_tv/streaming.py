"""Optional Movie of the Night enrichment. Only TMDB-confirmed PL offers qualify."""

import os
import re
from urllib.parse import quote

import httpx

# TMDB provider -> service identifier, accepted TV app names, safe title URL.
SERVICES = {
    8: (
        "netflix",
        ("Netflix",),
        r"https://(?:www\.)?netflix\.com/(?:[a-z]{2}/)?(?:title|watch)/(\d+)",
    ),
    9: (
        "prime",
        ("Prime Video", "Amazon Prime Video"),
        r"https://www\.primevideo\.com/detail/[\w/-]+",
    ),
    119: (
        "prime",
        ("Prime Video", "Amazon Prime Video"),
        r"https://www\.primevideo\.com/detail/[\w/-]+",
    ),
    337: ("disney", ("Disney+",), r"https://www\.disneyplus\.com/[\w/-]+"),
    1899: ("hbo", ("HBO Max", "Max"), r"https://play\.(?:hbo)?max\.com/[\w/-]+"),
    350: (
        "apple",
        ("Apple TV", "Apple TV+"),
        r"https://tv\.apple\.com/pl/(?:movie|show)/[\w-]+/umc\.cmc\.[a-zA-Z0-9]+",
    ),
}


def title_link(provider: int, url: str) -> str:
    if provider not in SERVICES or not isinstance(url, str) or len(url) > 2048:
        return ""
    match = re.fullmatch(SERVICES[provider][2], url.partition("?")[0])
    if not match:
        return ""
    if provider == 8:
        return f"https://www.netflix.com/title/{match[1]}?source=30"
    return match[0]


def enrich(title, options):
    for offer in title["offers"]:
        pid = offer["provider_id"]
        if pid not in SERVICES or offer["kind"] not in {"flatrate", "free"}:
            continue
        expected = "subscription" if offer["kind"] == "flatrate" else "free"
        fallback = None
        for opt in options:
            if (
                opt["service"]["id"] != SERVICES[pid][0]
                or opt["type"] != expected
                or opt.get("addon")
            ):
                continue
            link = title_link(pid, opt.get("link", ""))
            if fallback is None or link:
                fallback = dict(
                    quality=opt.get("quality") or "",
                    audio=[x["language"] for x in (opt.get("audios") or [])],
                    subtitles=[x["locale"]["language"] for x in (opt.get("subtitles") or [])],
                    link=link,
                )
            if link:
                break
        if fallback is not None:
            offer.update(fallback)


async def supplement(titles):
    key = os.getenv("STREAMING_AVAILABILITY_KEY")
    if not key:
        return
    async with httpx.AsyncClient(
        base_url="https://api.movieofthenight.com/v4/", headers={"X-API-Key": key}, timeout=5
    ) as client:
        for title in titles:
            if not any(o["provider_id"] in SERVICES for o in title["offers"]):
                continue
            identifier = quote(title["id"].replace("-", "/"), safe="")
            try:
                response = await client.get(f"shows/{identifier}", params={"country": "pl"})
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                payload = response.json()
                media, number = title["id"].split("-", 1)
                show_type = "movie" if media == "movie" else "series"
                tmdb = str(payload.get("tmdbId"))
                if tmdb != f"{media}/{number}" and not (
                    tmdb == number and payload.get("showType") == show_type
                ):
                    continue
                enrich(title, payload["streamingOptions"]["pl"])
            except httpx.HTTPError:
                break
            except (KeyError, ValueError, TypeError, AttributeError):
                continue


class IncompleteFeed(Exception):
    """Keep the received hints, but do not acknowledge this feed interval."""

    def __init__(self, pending, new):
        super().__init__("incomplete_streaming_feed")
        self.pending = list(pending)
        self.new = new


async def changes(providers, since, known):
    """Bounded PL feed. Treat changes only as hints for a fresh TMDB check."""
    key = os.getenv("STREAMING_AVAILABILITY_KEY", "").strip()
    services = {SERVICES[p][0] for p in providers if p in SERVICES}
    if not key or not services:
        return [], set()
    catalogs = ",".join(
        f"{name}.{kind}" for name in sorted(services) for kind in ("subscription", "free")
    )
    pending = {}
    new = set()
    async with httpx.AsyncClient(
        base_url="https://api.movieofthenight.com/v4/", headers={"X-API-Key": key}, timeout=5
    ) as client:
        for kind in ("removed", "updated", "new"):
            params = {
                "country": "pl",
                "catalogs": catalogs,
                "item_type": "show",
                "change_type": kind,
                "from": since,
                "order_direction": "desc",
            }
            try:
                for _ in range(2):
                    response = await client.get("changes", params=params)
                    response.raise_for_status()
                    payload = response.json()
                    for event in payload["changes"]:
                        show = payload["shows"].get(str(event["showId"])) or {}
                        ref = show.get("tmdbId") or ""
                        if not re.fullmatch(r"(?:movie|tv)/[1-9][0-9]{0,11}", ref):
                            continue
                        identifier = ref.replace("/", "-")
                        if kind == "new":
                            new.add(identifier)
                        elif identifier not in known:
                            continue
                        pending[identifier] = None
                    if not payload.get("hasMore"):
                        break
                    if not payload.get("nextCursor"):
                        raise IncompleteFeed(pending, new)
                    params["cursor"] = payload["nextCursor"]
            except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError) as exc:
                raise IncompleteFeed(pending, new) from exc
    return list(pending), new
