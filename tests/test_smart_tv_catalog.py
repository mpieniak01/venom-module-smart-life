"""Offline checks for TMDB, IMDb and Filmweb imports."""

import asyncio

import httpx
import pytest

from venom_module_smart_home.smart_tv.importers import parse_csv
from venom_module_smart_home.smart_tv.tmdb import TMDB


def test_filmweb_watched_and_watchlist():
    data = (
        '\ufeffTitle,Year,WatchedDate,Rating10\r\n"Życie, film",2010,2019-01-02,8\n\nDevs,2020,,\n'
    )
    watched, neutral = parse_csv(data.encode(), "tv", False)
    assert watched == {
        "title": "Życie, film",
        "year": 2010,
        "kind": "tv",
        "watchlist": False,
        "rating": 8,
        "date": "2019-01-02",
        "imdb_id": "",
    }
    assert neutral["rating"] is None and neutral["date"] == ""
    (listed,) = parse_csv(b"Title,Year\nDevs,2020\n", "tv", True)
    assert listed["watchlist"] and listed["rating"] is None


def test_imdb_ratings_and_lists():
    content = (
        b"Const;Your Rating;Date Rated;Title;Title Type;Year;IMDb Rating\n"
        b"tt1234567;10;2023-02-01;Devs;TV Mini Series;2020;7.9\n"
        b"tt2345678;1;;A;Movie;2019;8.5\n"
        b"tt3456789;4;;Pilot;TV Episode;2021;9.1"
    )
    tv, film, episode = parse_csv(content, "auto", False)
    assert tv["kind"] == "tv" and tv["rating"] == 10 and tv["imdb_id"] == "tt1234567"
    assert film["kind"] == "movie" and film["rating"] == 1
    assert episode["kind"] == "unsupported"
    assert parse_csv(content, "auto", True)[0]["rating"] is None


@pytest.mark.parametrize(
    "data",
    [
        b"Title,Rating10\nMovie,11",
        b"Title,Your Rating\nMovie,0",
        b"Title\n",
        b"title\n\x00",
        b"Title,Const\nMovie,../tv",
        b"Year\n2020",
        b"Title\nA,B",
        b"Title\n\xff",
        b"Title,WatchedDate\nMovie,2023-02-30",
        b"Title,Year\nA,22",
        b"Title,Year\n,2000",
    ],
)
def test_bad_files(data):
    with pytest.raises(ValueError):
        parse_csv(data, "auto", False)


TV = {
    "id": 11,
    "name": "Devs",
    "original_name": "Devs",
    "first_air_date": "2020-03-05",
    "media_type": "tv",
}
MOVIE = {"id": 42, "title": "Devs", "release_date": "2020-02-11", "media_type": "movie"}
DETAILED = {
    **TV,
    "external_ids": {"imdb_id": "tt1234567"},
    "poster_path": "/ok.jpg",
    "genres": [{"name": "Dramat"}],
    "keywords": {"results": [{"name": "ai"}]},
    "created_by": [{"name": "A"}],
    "credits": {"cast": [{"name": "B"}], "crew": [{"job": "Director", "name": "A"}]},
    "watch/providers": {
        "results": {
            "US": {"flatrate": [{"provider_id": 1}]},
            "PL": {
                "rent": [{"provider_id": 2}],
                "buy": [{"provider_id": 3}],
                "flatrate": [{"provider_id": 4}],
                "free": [{"provider_id": 5}],
                "ads": [{"provider_id": 6}],
            },
        }
    },
}


@pytest.fixture
def api(monkeypatch):
    def install(handler):
        raw_client = httpx.AsyncClient

        def factory(**kwargs):
            return raw_client(transport=httpx.MockTransport(handler), **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", factory)
        return TMDB("token")

    return install


def test_discovery(api):
    def respond(request):
        p = request.url.params
        assert request.url.host == "api.themoviedb.org"
        assert request.headers["authorization"] == "Bearer token"
        assert p["language"] == "pl-PL" and p["watch_region"] == "PL"
        movie = request.url.path.endswith("/movie")
        if "/watch/providers/" in request.url.path:
            items = [{"provider_id": 7, "provider_name": "B"}]
            if movie:
                items.append({"provider_id": 8, "provider_name": "A"})
            return httpx.Response(200, json={"results": items})
        assert p["with_watch_providers"] == "7|8"
        assert p["with_watch_monetization_types"] == "flatrate|free"
        assert p["page"] == "2" and p["include_adult"] == "false"
        assert p["sort_by"] == ("primary_release_date.desc" if movie else "first_air_date.desc")
        return httpx.Response(200, json={"results": [MOVIE if movie else TV, {"adult": True}]})

    async def scenario():
        async with api(respond) as client:
            assert await client.providers() == [{"id": 8, "name": "A"}, {"id": 7, "name": "B"}]
            assert await client.discover([]) == []
            result = await client.discover([7, 8], new=True, page=2)
            assert [item["id"] for item in result] == ["movie-42", "tv-11"]

    asyncio.run(scenario())


def test_title_resolution_and_metadata(api):
    def respond(request):
        if request.url.path == "/3/search/multi":
            assert request.url.params["query"] == "Devs"
            return httpx.Response(200, json={"results": [TV, MOVIE, {"media_type": "person"}]})
        assert request.url.path == "/3/tv/11"
        return httpx.Response(200, json=DETAILED)

    async def scenario():
        client = api(respond)
        row = {"title": "Devs", "kind": "auto", "year": 2020}
        assert await client.resolve(row) is None
        assert await client.resolve({**row, "year": None}) is None
        assert await client.resolve({**row, "year": 2000}) is None
        assert await client.resolve({**row, "kind": "unsupported"}) is None
        title = await client.resolve({**row, "kind": "tv"})
        assert title["id"] == "tv-11" and title["year"] == 2020
        assert title["offers"] == [
            {"provider_id": 4, "kind": "flatrate"},
            {"provider_id": 5, "kind": "free"},
        ]
        assert title["genres"] == ["Dramat"] and title["keywords"] == ["ai"]
        assert title["creators"] == ["A"] and title["cast"] == ["B"]
        assert title["poster"] == "https://image.tmdb.org/t/p/w500/ok.jpg"
        with pytest.raises(ValueError):
            await client.details("movie-123/../456")

    asyncio.run(scenario())


def test_find_imdb_requires_confirmation(api):
    def respond(request):
        if "/find/" in request.url.path:
            assert request.url.params["external_source"] == "imdb_id"
            return httpx.Response(200, json={"tv_results": [TV]})
        if request.url.path.endswith("watch/providers"):
            return httpx.Response(200, json={"results": {}})
        return httpx.Response(200, json={**TV, "external_ids": {"imdb_id": "tt1234567"}})

    async def scenario():
        client = api(respond)
        row = {"kind": "auto", "imdb_id": "tt1234567"}
        found = await client.resolve(row)
        assert found["id"] == "tv-11" and found["offers"] == []
        assert await client.resolve({**row, "kind": "movie"}) is None
        assert await client.resolve({**row, "imdb_id": "tt1234568"}) is None
        assert await client.resolve({**row, "imdb_id": "invalid"}) is None

    asyncio.run(scenario())


def test_quota_and_invalid_responses(api):
    responses = iter(
        [
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, json={"results": []}),
            httpx.Response(200, text="oops"),
            httpx.Response(200, json={}),
            httpx.Response(429, headers={"Retry-After": "60"}),
        ]
    )

    async def scenario():
        client = api(lambda request: next(responses))
        assert await client.search("A") == []
        for _ in range(2):
            with pytest.raises(httpx.DecodingError):
                await client.search("B")
        with pytest.raises(httpx.HTTPStatusError):
            await client.search("C")
        with pytest.raises(httpx.HTTPError, match="rate_limited"):
            await client.search("D")

    asyncio.run(scenario())


def test_removed_titles_are_unmatched_while_upstream_errors_propagate(api):
    responses = iter([httpx.Response(404), httpx.Response(503)])
    client = api(lambda request: next(responses))
    row = {"kind": "auto", "imdb_id": "tt7654321"}
    assert asyncio.run(client.resolve(row)) is None
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(client.resolve(row))


def test_cast_includes_supporting_performers_without_extra_requests():
    from venom_module_smart_home.smart_tv.tmdb import _metadata

    cast = [dict(id=i, name=f"Actor {i}", character=f"Role {i}") for i in range(1, 21)]
    result = _metadata(dict(DETAILED, credits={"cast": cast}), "tv")
    assert result["cast"][-1] == "Actor 20"
    assert result["cast_ids"]["Actor 20"] == 20
    assert result["characters"]["Actor 20"] == "Role 20"
