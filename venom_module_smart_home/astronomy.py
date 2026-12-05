from __future__ import annotations

from bisect import bisect_right
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path

from skyfield import almanac, api

from .weather_source import BEMOWO_LATITUDE, BEMOWO_LONGITUDE, BEMOWO_TIMEZONE, WARSAW

FIRST_DAY = date(1851, 1, 1)
LAST_DAY = date(2148, 12, 31)
STEP_MINUTES = 5
_DAY = timedelta(days=1)
_HORIZONS = {
    "astronomical": -18.0, "nautical": -12.0, "civil": -6.0,
    "blue": -4.0, "horizon": -0.8333, "golden": 6.0,
}
_MODES = {
    "twilight": ("astronomical", "nautical", "civil", "horizon"),
    "magic": ("civil", "blue", "golden"),
}
_BANDS = {
    "twilight": ("night", "astronomical", "nautical", "civil", "day"),
    "magic": ("night", "blue", "golden", "day"),
}


def _stamp(t) -> int:
    return round(t.utc_datetime().timestamp() * 1000)


@lru_cache(maxsize=2)
def _load(path: Path):
    # Load a local ephemeris and use Skyfield's bundled time scales.
    return api.load_file(str(path)), api.load.timescale(builtin=True)


def _events(observer, target, start, end, **kwargs) -> dict[str, int | None]:
    pairs = {
        "rise": almanac.find_risings(observer, target, start, end, **kwargs),
        "set": almanac.find_settings(observer, target, start, end, **kwargs),
    }
    return {
        label: next((_stamp(t) for t, crossed in zip(times, mask) if crossed), None)
        for label, (times, mask) in pairs.items()
    }


def _bands(mode, crossings, observer, sun, scale, start, end) -> list[dict]:
    keys = _MODES[mode]
    limits = [_HORIZONS[key] for key in keys]
    edges = sorted({
        start, end, *(t for key in keys for t in crossings[key].values() if t is not None),
    })
    points = scale.from_datetimes([
        datetime.fromtimestamp((a + b) / 2000, UTC) for a, b in zip(edges, edges[1:])
    ])
    heights = observer.at(points).observe(sun).apparent().altaz()[0].degrees
    return [
        {"start": a, "end": b, "kind": _BANDS[mode][bisect_right(limits, height)]}
        for a, b, height in zip(edges, edges[1:], heights)
    ]


@lru_cache(maxsize=4)
def _seasons(path: Path, year: int) -> list[dict]:
    kernel, scale = _load(path)
    start, end = scale.utc(year, 1, 1), scale.utc(year + 2, 1, 1)
    times, labels = almanac.find_discrete(start, end, almanac.seasons(kernel))
    return [{"time": _stamp(t), "code": int(label)} for t, label in zip(times, labels)]


def _positions(kernel, observer, earth, sun, moon, times, ticks, new_moons):
    apparent_sun = observer.at(times).observe(sun).apparent()
    apparent_moon = observer.at(times).observe(moon).apparent()
    sun_alt, sun_az, _ = apparent_sun.altaz()
    moon_alt, moon_az, _ = apparent_moon.altaz()
    earth_at_time = earth.at(times)
    sun_dist = earth_at_time.observe(sun).distance().au
    moon_dist = earth_at_time.observe(moon).distance().km
    illumination = apparent_moon.fraction_illuminated(sun) * 100
    cycle = almanac.moon_phase(kernel, times).degrees
    sun_rows = [[round(a, 2), round(z, 2), round(d, 6)]
                for a, z, d in zip(sun_alt.degrees, sun_az.degrees, sun_dist)]
    moon_rows = []
    moon_data = zip(ticks, moon_alt.degrees, moon_az.degrees, moon_dist, illumination, cycle)
    for tick, a, z, d, lit, phase in moon_data:
        new_moon = new_moons[bisect_right(new_moons, tick) - 1]
        age = (tick - new_moon) / 86_400_000
        moon_rows.append([round(a, 2), round(z, 2), round(d), round(lit, 2),
                          round(age, 2), round(phase, 2)])
    return {"sun": sun_rows, "moon": moon_rows}


@lru_cache(maxsize=32)
def astronomy_day(path: Path, day: date) -> dict:
    kernel, scale = _load(path)
    earth, sun, moon = (kernel[name] for name in ("earth", "sun", "moon"))
    observer = earth + api.wgs84.latlon(BEMOWO_LATITUDE, BEMOWO_LONGITUDE, elevation_m=108)
    local_start = datetime.combine(day, time.min, WARSAW)
    local_end = datetime.combine(day + _DAY, time.min, WARSAW)
    start, end = scale.from_datetimes([local_start, local_end])
    first, last = _stamp(start), _stamp(end)
    ticks = range(first, last, STEP_MINUTES * 60_000)
    times = scale.from_datetimes([datetime.fromtimestamp(t / 1000, UTC) for t in ticks])

    crossings = {
        key: _events(observer, sun, start, end, horizon_degrees=height)
        for key, height in _HORIZONS.items()
    }
    moon_events = _events(observer, moon, start, end)
    transits = almanac.find_transits(observer, sun, start, end)
    transit = transits[0]
    height = observer.at(transit).observe(sun).apparent().altaz()[0].degrees
    bands = {
        mode: _bands(mode, crossings, observer, sun, scale, first, last) for mode in _MODES
    }
    daylight = sum(b["end"] - b["start"] for b in bands["twilight"] if b["kind"] == "day")

    low = scale.from_datetime(local_start - timedelta(days=36))
    high = scale.from_datetime(local_end + timedelta(days=36))
    events, codes = almanac.find_discrete(low, high, almanac.moon_phases(kernel))
    phases = [{"time": _stamp(t), "code": int(code)} for t, code in zip(events, codes)]
    new_moons = [p["time"] for p in phases if p["code"] == 0]
    return {
        "day": day.isoformat(), "timezone": BEMOWO_TIMEZONE,
        "start": first, "end": last, "step_minutes": STEP_MINUTES,
        "positions": _positions(kernel, observer, earth, sun, moon, times, ticks, new_moons),
        "crossings": crossings, "moon": moon_events, "bands": bands,
        "daylight_minutes": round(daylight / 60_000),
        "night_minutes": round((last - first - daylight) / 60_000),
        "transit": {"time": _stamp(transit), "altitude": round(height, 2)},
        "phases": [p for p in phases if p["time"] >= first][:4],
        "seasons": [e for e in _seasons(path, day.year) if e["time"] >= first][:4],
    }
