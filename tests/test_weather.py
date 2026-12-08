from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from venom_core.api import transport_access
from venom_core.config import SETTINGS

from venom_module_smart_home import weather_store as store
from venom_module_smart_home.api import smart_home, weather

PREFIX = "/api/v1/smart-home/weather"
LOCAL_URL = "http://localhost:3300"
NOW = datetime(2026, 12, 5, 15, 20, tzinfo=UTC)


def sample(when, values, *, kind="weather", source="open_meteo"):
    return {"kind": kind, "source": source, "time": when, "values": values, "units": {}}


@pytest.fixture
def client(monkeypatch, tmp_path):
    app = FastAPI()
    app.add_middleware(transport_access.TransportAccessMiddleware)
    app.include_router(smart_home.router)
    monkeypatch.setattr(weather, "weather_path", lambda: tmp_path / "weather.sqlite3")
    return TestClient(app, base_url=LOCAL_URL, client=("127.0.0.1", 1))


def test_refresh_is_operator_only_and_requires_same_origin(client):
    assert client.get(f"{PREFIX}/capabilities").json() == {"enabled": True}
    cross_site = {"Sec-Fetch-Site": "cross-site"}
    assert client.get(f"{PREFIX}/series", headers=cross_site).status_code == 403
    assert client.post(f"{PREFIX}/refresh").status_code == 403
    other_origin = {"Origin": "http://localhost:9999"}
    assert client.post(f"{PREFIX}/refresh", headers=other_origin).status_code == 403
    assert client.get(f"{PREFIX}/series").headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("use_https_proxy", [False, True])
def test_api_keeps_last_data_without_repeating_a_refresh(
    client, monkeypatch, tmp_path, use_https_proxy
):
    headers = {"Origin": LOCAL_URL}
    if use_https_proxy:
        if not hasattr(transport_access, "is_same_origin_request"):
            pytest.skip("HTTPS origin validation requires the paired Venom core update")
        host = "venom.test:3443"
        origin = f"https://{host}"
        monkeypatch.setattr(SETTINGS, "VENOM_OPERATOR_ACCESS", "trusted_lan")
        monkeypatch.setattr(SETTINGS, "VENOM_LAN_ORIGINS", origin)
        headers = {
            "Origin": origin,
            "Host": host,
            "X-Venom-Proxy": "1",
            "X-Venom-Shared-Entry": "1",
            "X-Venom-Client-Address": "127.0.0.1",
        }
    calls = []

    def collect(start, end, *, archive):
        calls.append((start, end, archive))
        return [
            sample(store.utc_hour(end.replace(minute=0, second=0, microsecond=0)), {"temp": 1}),
            sample(store.utc_hour(end + timedelta(hours=1)), {"temp": 9}),
            sample(store.utc_hour(start - timedelta(hours=1)), {"temp": 8}),
        ], {"air": "unavailable"}

    monkeypatch.setattr(weather, "collect_weather", collect)
    monkeypatch.setattr(smart_home, "ensure_module_mutation_allowed", lambda **_: None)
    monkeypatch.setattr(weather, "ensure_module_mutation_allowed", lambda **_: None)
    assert client.get(f"{PREFIX}/series").json()["status"] == "empty"
    assert not (tmp_path / "weather.sqlite3").exists()

    assert client.post(f"{PREFIX}/refresh", headers=headers).json() == {"status": "refreshing"}
    assert client.post(f"{PREFIX}/refresh", headers=headers).json() == {"status": "partial"}
    assert len(calls) == 1
    assert calls[0][:2] == store.live_window(calls[0][1])
    assert calls[0][2] is False

    series = client.get(f"{PREFIX}/series").json()
    assert series["status"] == "partial"
    assert series["updated_at"] is not None
    assert [row["values"] for row in series["samples"]] == [{"temp": 1}]
    assert series["latest"] == series["samples"]


def test_storage_error_is_503(client, monkeypatch):
    def fail(*_args):
        raise sqlite3.DatabaseError("private storage path")

    monkeypatch.setattr(weather, "weather_data", fail)
    response = client.get(f"{PREFIX}/series")
    assert response.status_code == 503
    assert response.json() == {"detail": "weather_data_unavailable"}


def test_refresh_is_atomic_with_exactly_sixty_minutes_between_attempts(tmp_path):
    path = tmp_path / "weather.sqlite3"

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(lambda _: store.claim_refresh(path, NOW), range(8))) == 1

    assert not store.claim_refresh(path, NOW + timedelta(hours=1, microseconds=-1))
    assert store.refresh_status(path, NOW + timedelta(hours=1)) == "error"
    following = NOW + timedelta(hours=1)
    assert store.claim_refresh(path, following)
    assert store.finish_refresh(path, NOW, following, [], {}) == "refreshing"
    assert store.refresh_status(path, following) == "refreshing"


def test_live_window_uses_local_midnight_across_daylight_saving():
    now = datetime(2026, 10, 26, 10, tzinfo=UTC)
    start, end = store.live_window(now)
    assert start == datetime(2026, 10, 24, 22, tzinfo=UTC)
    assert end == now


def test_refresh_merges_missing_values_and_keeps_stored_values_after_errors(tmp_path):
    path = tmp_path / "weather.sqlite3"
    when = "2026-12-05T15:00:00Z"
    assert store.claim_refresh(path, NOW)
    assert store.finish_refresh(
        path, NOW, NOW, [sample(when, {"temp": 0, "rain": None})], {}
    ) == "ready"
    following = NOW + timedelta(hours=1)
    assert store.claim_refresh(path, following)
    assert store.finish_refresh(
        path, following, following, [sample(when, {"temp": 10, "rain": 0})], {}
    ) == "ready"
    failed = following + timedelta(hours=1)
    assert store.claim_refresh(path, failed)
    assert store.finish_refresh(path, failed, failed, [], {"weather": "offline"}) == "error"
    data = store.weather_data(path, "24h", failed)
    assert data["status"] == "error"
    assert data["updated_at"] == store.iso_utc(following)
    assert data["latest"][0]["values"] == {"temp": 0, "rain": 0}


def test_archive_is_readable_as_daily_chart_or_hourly_local_day(tmp_path):
    path = tmp_path / "weather.sqlite3"
    rows = [
        sample("2026-10-25T00:00:00Z", {
            "precipitation": 1, "temperature_2m": 0, "wind_direction_10m": 350,
            "wind_gusts_10m": 12, "weather_code": 51,
        }),
        sample("2026-10-25T01:00:00Z", {
            "precipitation": 2, "temperature_2m": 4, "wind_direction_10m": 10,
            "wind_gusts_10m": 2, "weather_code": 3,
        }),
        sample("2026-10-25", {"moon_phase": 0.3}, kind="astronomy"),
        sample("2026-10-26", {"moon_phase": 0.4}, kind="astronomy"),
    ]
    through = datetime(2026, 10, 25, 23, tzinfo=UTC) - timedelta(hours=1)
    assert store.save_archive(path, rows, NOW, through) == 3
    assert store.save_archive(path, rows, NOW, through) == 0
    data = store.weather_data(path, "all", NOW)
    assert data["granularity"] == "day"
    assert data["status"] == "ready"
    assert data["samples"][1]["values"] == {
        "precipitation": 3, "temperature_2m": 2, "wind_direction_10m": 0,
        "wind_gusts_10m": 12, "weather_code": 3,
    }

    detail = store.weather_data(path, "all", NOW, date(2026, 10, 25))
    assert detail["granularity"] == "hour"
    assert [row["time"] for row in detail["samples"]] == [
        "2026-10-25", "2026-10-25T00:00:00Z", "2026-10-25T01:00:00Z",
    ]
    assert store.weather_data(path, "all", NOW, date(2026, 12, 6))["samples"] == []


def test_astronomy_date_and_operator_access(client, monkeypatch, tmp_path):
    seen = []

    def data(path, day):
        seen.append((path, day))
        return {"day": day.isoformat()}

    monkeypatch.setattr(weather, "astronomy_day", data)
    endpoint = f"{PREFIX}/astronomy"
    assert client.get(endpoint, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get(endpoint, params={"day": "1849-01-01"}).status_code == 422
    response = client.get(endpoint, params={"day": "2024-10-14"})
    assert response.json() == {"day": "2024-10-14"}
    assert response.headers["Cache-Control"] == "no-store"
    assert seen == [(tmp_path / "de440s.bsp", date(2024, 10, 14))]


def test_astronomy_missing_ephemeris_returns_503(client, monkeypatch):
    def missing(*_args):
        raise FileNotFoundError("test ephemeris")

    monkeypatch.setattr(weather, "astronomy_day", missing)
    response = client.get(f"{PREFIX}/astronomy", params={"day": "2026-12-05"})
    assert response.status_code == 503
    assert response.json() == {"detail": "astronomy_unavailable"}
