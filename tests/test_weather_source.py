from datetime import UTC, datetime

import httpx
import pytest

from venom_module_smart_home import weather_source

TIMES = [
    "2024-10-26T23:00",
    "2024-10-27T00:00",
    "2024-10-27T01:00+00:00",
    "2024-10-27T02:00",
]
START = datetime(2024, 10, 27, tzinfo=UTC)
END = datetime(2024, 10, 27, 1, 25, tzinfo=UTC)


def weather_response():
    return {
        "hourly": {
            "time": TIMES,
            "temperature_2m": [8, 7.3, 7.1, 7],
            "precipitation": [1.4, 0, None],
        },
        "hourly_units": {"temperature_2m": "°C", "precipitation": "mm"},
        "daily": {
            "time": ["2024-10-26", "2024-10-27"],
            "sunrise": ["2024-10-26T05:21", "2024-10-27T05:23"],
            "sunset": ["2024-10-26T15:18", "2024-10-27T15:16"],
            "moonrise": ["2024-10-26T23:33", None],
            "moonset": ["2024-10-26T13:42", "2024-10-27T13:53"],
            "moon_phase": [0.818, 0.849],
            "daylight_duration": [35793.5, 35564.19],
        },
        "daily_units": {
            "sunrise": "iso8601",
            "sunset": "iso8601",
            "moonrise": "iso8601",
            "moonset": "iso8601",
            "moon_phase": "fraction",
            "daylight_duration": "s",
        },
    }


def air_response():
    return {
        "hourly": {
            "time": TIMES,
            "pm2_5": [20.1, 20.6, 18.6, 18],
            "birch_pollen": [0, 0, 0, 0],
        },
        "hourly_units": {"pm2_5": "μg/m³", "birch_pollen": "grains/m³"},
    }


def mock_responses(monkeypatch, *replies):
    requests = []
    remaining = iter(replies)
    client_class = httpx.Client

    def send(request):
        requests.append(request)
        status, response = next(remaining)
        return httpx.Response(status, json=response)

    def test_client(**kwargs):
        kwargs['transport'] = httpx.MockTransport(send)
        return client_class(**kwargs)

    monkeypatch.setattr(weather_source.httpx, "Client", test_client)
    return requests


@pytest.mark.parametrize(
    ("archive", "source", "url", "model"),
    [
        (False, "open_meteo", weather_source.FORECAST_URL, "best_match"),
        (True, "open_meteo_ifs", weather_source.ARCHIVE_URL, "ecmwf_ifs"),
    ],
)
def test_inclusive_hours_and_local_astronomy_day(monkeypatch, archive, source, url, model):
    requests = mock_responses(monkeypatch, (200, weather_response()), (200, air_response()))

    rows, errors = weather_source.collect_weather(START, END, archive=archive)

    assert errors == {}
    assert len(requests) == 2
    assert str(requests[0].url.copy_with(query=None)) == url
    assert requests[0].url.params["models"] == model
    assert requests[0].url.params["start_date"] == "2024-10-26"
    assert requests[0].url.params["end_date"] == "2024-10-27"
    assert requests[1].url.params["domains"] == "cams_europe"
    for request in requests:
        assert request.url.params["timezone"] == "GMT"
        assert request.url.params["latitude"] == "52.24"
        assert request.url.params["longitude"] == "20.91"
        assert request.url.params["start_hour"] == "2024-10-27T00:00"
        assert request.url.params["end_hour"] == "2024-10-27T01:00"

    weather = [row for row in rows if row["kind"] == "weather"]
    air = [row for row in rows if row["kind"] == "air"]
    assert [row["time"] for row in weather] == [f"2024-10-27T0{i}:00:00Z" for i in range(2)]
    assert {row["source"] for row in weather} == {source}
    assert [row["values"]["precipitation"] for row in weather] == [0, None]
    assert weather[0]["units"]["precipitation"] == "mm"
    assert air[0]["source"] == "cams_europe"
    assert air[1]["values"]["birch_pollen"] == 0
    astronomy = next(row for row in rows if row["kind"] == "astronomy")
    assert astronomy["time"] == "2024-10-27"
    assert astronomy["source"] == "open_meteo"
    assert astronomy["values"] == {
        "sunrise": "2024-10-27T05:23:00Z",
        "sunset": "2024-10-27T15:16:00Z",
        "moonrise": "2024-10-26T23:33:00Z",
        "moonset": "2024-10-27T13:53:00Z",
        "moon_phase": 0.849,
        "daylight_duration": 35564.19,
    }


def test_provider_failure_keeps_available_series(monkeypatch):
    mock_responses(monkeypatch, (503, {"reason": "upstream detail"}), (200, air_response()))

    rows, errors = weather_source.collect_weather(START, END, archive=False)

    assert {row["kind"] for row in rows} == {"air"}
    assert set(errors) == {"weather", "astronomy"}
    assert all("upstream detail" not in error for error in errors.values())


def test_independent_response_validation(monkeypatch):
    weather = weather_response()
    weather["hourly"]["time"] = [42]
    mock_responses(monkeypatch, (200, weather), (200, {"error": True}))

    rows, errors = weather_source.collect_weather(START, END, archive=False)

    assert {row["kind"] for row in rows} == {"astronomy"}
    assert set(errors) == {"weather", "air"}


def test_missing_astronomy_and_empty_air_are_reported(monkeypatch):
    weather = weather_response()
    weather["daily"]["time"] = None
    air = air_response()
    air["hourly"]["pm2_5"] = [None] * 4
    air["hourly"]["birch_pollen"] = [False] * 4
    mock_responses(monkeypatch, (200, weather), (200, air))

    rows, errors = weather_source.collect_weather(START, END, archive=True)

    assert {row["kind"] for row in rows} == {"weather"}
    assert set(errors) == {"astronomy", "air"}


def test_interval_without_an_hour_fetches_only_astronomy(monkeypatch):
    requests = mock_responses(monkeypatch, (200, weather_response()))

    rows, errors = weather_source.collect_weather(
        datetime(2024, 10, 27, 1, 5, tzinfo=UTC), END, archive=False
    )

    assert len(requests) == 1
    assert "hourly" not in requests[0].url.params
    assert "start_hour" not in requests[0].url.params
    assert {row["kind"] for row in rows} == {"astronomy"}
    assert errors == {}


@pytest.mark.parametrize(
    ("start", "end"),
    [(END, START), (START.replace(tzinfo=None), END)],
)
def test_invalid_intervals_fail_before_requests(start, end):
    with pytest.raises(ValueError, match="time-aware interval"):
        weather_source.collect_weather(start, end, archive=False)
