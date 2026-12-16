"""No device, streaming credentials or external network needed."""

from asyncio import run
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from venom_module_smart_home.api import smart_home as home
from venom_module_smart_home.smart_tv import playback, streaming

LINK = "https://www.netflix.com/pl/title/1234?trk=discard"
CANONICAL = "https://www.netflix.com/title/1234?source=30"
TV = "media_player.tv"


def test_title_whitelist():
    assert streaming.title_link(8, "https://www.netflix.com/pl/title/80057281") == (
        "https://www.netflix.com/title/80057281?source=30"
    )
    assert streaming.title_link(8, LINK) == CANONICAL
    assert streaming.title_link(8, CANONICAL) == CANONICAL
    assert streaming.title_link(8, "https://netflix.com/watch/1234") == CANONICAL
    assert not streaming.title_link(8, "https://netflix.com.example.org/title/1234")
    assert not streaming.title_link(8, "https://netflix.com/title/../1234")
    assert not streaming.title_link(8, "https://netflix.com/logout")
    assert not streaming.title_link(337, LINK)
    assert not streaming.title_link(999, LINK)
    apple = "https://tv.apple.com/pl/show/devs/umc.cmc.12345"
    assert streaming.title_link(350, apple + "?utm=x") == apple


def test_supplement_only_for_already_verified_offers(monkeypatch):
    monkeypatch.delenv("STREAMING_AVAILABILITY_KEY", raising=False)
    titles = [
        {"id": f"tv-{n}", "offers": [{"provider_id": 8, "kind": "flatrate"}]} for n in range(1, 8)
    ]
    titles.insert(0, {"id": "movie-1", "offers": [{"provider_id": 11111, "kind": "free"}]})
    active = {
        "type": "subscription",
        "service": {"id": "netflix"},
        "link": LINK,
        "quality": "uhd",
        "audios": [{"language": "pl"}],
        "subtitles": [{"locale": {"language": "en"}}],
    }
    options = [
        dict(active, type="rent", quality="sd"),
        dict(active, type="free", quality="sd"),
        dict(active, addon={"id": "extra"}, quality="sd"),
        dict(active, service={"id": "prime"}, quality="sd"),
        active,
    ]
    calls = []

    def respond(request):
        calls.append(request)
        n = len(calls)
        assert request.url.raw_path == f"/v4/shows/tv%2F{n}?country=pl".encode()
        assert request.headers["X-API-Key"] == "test-key"
        if n == 1:
            return httpx.Response(404)
        if n == 2:
            return httpx.Response(200, json={"tmdbId": "tv/2"})
        if n == 6:
            return httpx.Response(429)
        payload = {"tmdbId": f"tv/{n}", "streamingOptions": {"us": [active]}}
        if n >= 4:
            payload["streamingOptions"]["pl"] = options
        if n == 4:
            payload["tmdbId"] = "movie/4"
        return httpx.Response(200, json=payload)

    raw = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: raw(transport=httpx.MockTransport(respond), **kw)
    )
    run(streaming.supplement(titles))
    assert not calls
    monkeypatch.setenv("STREAMING_AVAILABILITY_KEY", "test-key")
    run(streaming.supplement(titles))
    assert len(calls) == 6
    for i, t in enumerate(titles):
        if i != 5:
            assert "link" not in t["offers"][0]
    assert titles[5]["offers"] == [
        {
            "provider_id": 8,
            "kind": "flatrate",
            "quality": "uhd",
            "audio": ["pl"],
            "subtitles": ["en"],
            "link": CANONICAL,
        }
    ]


@pytest.fixture
def tv(monkeypatch):
    device = SimpleNamespace(
        entity_id=TV,
        television=home.TelevisionConfig(
            remote="remote.tv",
            apps="select.tv",
            app_allowlist=["Netflix"],
        ),
    )
    settings = SimpleNamespace(devices=[device])
    state = SimpleNamespace(
        television=SimpleNamespace(
            power=SimpleNamespace(state="on"),
            apps=["Netflix"],
            remote=True,
        )
    )

    @asynccontextmanager
    async def client(token):
        assert token == "local"
        yield "client"

    monkeypatch.delenv("SMART_TV_CINEMA_SCENE", raising=False)
    monkeypatch.setattr(home, "load_config", lambda: (settings, "local"))
    monkeypatch.setattr(home, "home_assistant_client", client)
    for name in ("read_device", "query", "apply_power", "apply_tv", "run_scene"):
        monkeypatch.setattr(home, name, AsyncMock())
    home.read_device.return_value = state
    home.run_scene.return_value = {"accepted": True}
    return device, state


def test_netflix_title_on_active_tv(tv):
    url = "https://www.netflix.com/pl/title/80057281"
    assert run(playback.launch(TV, 8, "Netflix", url, False)) == {"level": "title"}
    home.query.assert_awaited_once_with(
        "client",
        "POST",
        "services/remote/turn_on",
        json={
            "entity_id": "remote.tv",
            "activity": "https://www.netflix.com/title/80057281?source=30",
        },
        timeout=15.0,
    )
    home.apply_power.assert_not_awaited()
    home.run_scene.assert_not_awaited()


def test_launch_power_and_optional_scene(tv, monkeypatch):
    device, state = tv
    home.read_device.return_value = SimpleNamespace(
        television=SimpleNamespace(power=SimpleNamespace(state="off"))
    )
    home.apply_power.return_value = SimpleNamespace(confirmed=True, device=state)
    monkeypatch.setenv("SMART_TV_CINEMA_SCENE", "cinema")
    assert run(playback.launch(TV, 8, "Netflix", LINK, True)) == {"level": "title"}
    home.apply_power.assert_awaited_once_with(device, "local", "on")
    home.query.assert_awaited_once_with(
        "client",
        "POST",
        "services/remote/turn_on",
        json={"entity_id": "remote.tv", "activity": CANONICAL},
        timeout=15.0,
    )
    home.apply_tv.assert_not_awaited()
    home.run_scene.assert_awaited_once_with("cinema")


@pytest.mark.parametrize("reason", ["no_url", "no_remote", "unsupported"])
def test_app_fallback(tv, reason):
    device, state = tv
    state.television.remote = reason != "no_remote"
    home.query.side_effect = HTTPException(502, "home_assistant_error")
    url = "" if reason == "no_url" else LINK
    assert run(playback.launch(TV, 8, "Netflix", url, False)) == {"level": "app"}
    assert home.query.await_count == int(reason == "unsupported")
    home.apply_tv.assert_awaited_once_with(
        device, "local", home.AppCommand(action="app", option="Netflix")
    )
    home.run_scene.assert_not_awaited()


def test_no_fallback_on_ha_auth_failure(tv):
    home.query.side_effect = HTTPException(502, "home_assistant_auth")
    with pytest.raises(HTTPException, match="home_assistant_auth"):
        run(playback.launch(TV, 8, "Netflix", LINK, False))
    home.apply_tv.assert_not_awaited()


def test_rejections_before_launch(tv):
    device, state = tv

    def denied(reason, scene=False):
        with pytest.raises(HTTPException, match=reason):
            run(playback.launch(TV, 8, "Netflix", LINK, scene))

    denied("scene_unavailable", True)
    state.television.apps = []
    denied("television_app_unavailable")
    state.television.power.state = None
    denied("device_unavailable")
    state.television.power.state = "off"
    device.television.app_allowlist = []
    denied("television_app_unavailable")
    home.apply_power.assert_not_awaited()
    device.television.app_allowlist = None
    home.apply_power.return_value = SimpleNamespace(confirmed=False)
    denied("television_power_unconfirmed")
    device.television = None
    denied("television_control_not_allowed")
    home.query.assert_not_awaited()
    home.apply_tv.assert_not_awaited()
    home.run_scene.assert_not_awaited()


def test_scene_failure_does_not_repeat_or_undo_tv_launch(tv, monkeypatch):
    monkeypatch.setenv("SMART_TV_CINEMA_SCENE", "cinema")
    home.run_scene.side_effect = [home.SceneNotFound("cinema"), {"confirmed": False}]
    for _ in range(2):
        assert run(playback.launch(TV, 8, "Netflix", LINK, True)) == {
            "level": "title",
            "scene_failed": True,
        }
    assert home.query.await_count == 2
    home.apply_tv.assert_not_awaited()
    home.apply_power.assert_not_awaited()


def test_pl_changes_feed_pagination_and_fallback(monkeypatch):
    calls = []

    def respond(request):
        params = request.url.params
        calls.append(params["change_type"])
        assert params["country"] == "pl" and params["from"] == "100"
        assert params["catalogs"] == "netflix.subscription,netflix.free"
        assert request.headers["X-API-Key"] == "key"
        if len(calls) == 5:
            return httpx.Response(429)
        if len(calls) == 4:
            assert params["cursor"] == "x:y"
        return httpx.Response(
            200,
            json={
                "changes": [{"showId": "1"}, {"showId": 2}, {"showId": "unknown"}],
                "shows": {"1": {"tmdbId": f"tv/{len(calls)}"}, "2": {"tmdbId": "movie/900"}},
                "hasMore": len(calls) == 3,
                "nextCursor": "x:y",
            },
        )

    raw = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: raw(transport=httpx.MockTransport(respond), **kw)
    )
    monkeypatch.setenv("STREAMING_AVAILABILITY_KEY", "key")
    ids, new = run(streaming.changes([8, 999], 100, {"tv-1", "tv-2"}))
    assert ids == ["tv-1", "tv-2", "tv-3", "movie-900", "tv-4"]
    assert new == {"tv-3", "tv-4", "movie-900"}
    assert calls == ["removed", "updated", "new", "new"]
    with pytest.raises(streaming.IncompleteFeed) as error:
        run(streaming.changes([8], 100, {}))
    assert error.value.pending == [] and not error.value.new


def test_choose_first_valid_link_or_first_eligible_metadata():
    title = {"offers": [{"provider_id": 8, "kind": "flatrate"}]}
    offer = title["offers"][0]
    option = {"service": {"id": "netflix"}, "type": "subscription"}
    options = [
        dict(option, link="https://invalid.example/path", quality="hd"),
        dict(option, quality="sd"),
    ]
    streaming.enrich(title, options)
    assert offer["link"] == "" and offer["quality"] == "hd"
    options.extend(
        [
            dict(option, link=LINK, quality="uhd", audios=[{"language": "pl"}]),
            dict(option, link="https://netflix.com/title/7", quality="sd"),
        ]
    )
    streaming.enrich(title, options)
    assert offer["link"] == CANONICAL and offer["quality"] == "uhd" and offer["audio"] == ["pl"]
