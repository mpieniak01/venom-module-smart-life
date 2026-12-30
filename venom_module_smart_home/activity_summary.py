"""One read-only activity summary from the same daily readings as Smart Life."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

_PERIOD_LABELS = {"today": "dzisiaj", "7d": "ostatnie 7 dni", "30d": "ostatnie 30 dni"}
_SOURCE_PRIORITY = {"health_connect": 3, "archive": 2, "mi_fitness": 1, "android": 0}


def _number(value: float, digits: int = 0) -> str:
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def _minutes(value: float) -> str:
    hours, minutes = divmod(round(value), 60)
    return f"{hours} godz. {minutes} min" if hours else f"{minutes} min"


def summarize_activity(payload: dict) -> str:
    # Use one source per metric and day. In particular a Health Connect total
    # can already include the samples from the watch and the phone.
    readings: dict[str, dict[str, tuple[int, dict]]] = {}
    series_list = payload["series"]
    if "movement_series" in payload:
        series_list = [
            item for item in series_list if item["metric"] not in {"steps", "distance"}
        ] + payload["movement_series"]
    for series in series_list:
        priority = _SOURCE_PRIORITY.get(series["source"], -1)
        days = readings.setdefault(series["metric"], {})
        for point in series["points"]:
            day = point["day"]
            if day and point["value"] is not None and (day not in days or priority > days[day][0]):
                days[day] = priority, point

    period = payload["period"]
    lines = [f"Aktywność · {_PERIOD_LABELS[period]} (Mi Fitness / Health Connect)"]
    partial = False
    for metric, label, unit, total in (
        ("steps", "Kroki", "", True),
        ("distance", "Dystans", "km", True),
        ("active_calories", "Kalorie aktywne", "kcal", True),
        ("total_calories", "Kalorie całkowite", "kcal", True),
        ("sleep", "Sen", "min", False),
        ("heart_rate", "Tętno", "bpm", False),
        ("resting_heart_rate", "Tętno spoczynkowe", "bpm", False),
        ("spo2", "SpO₂", "%", False),
        ("stress", "Stres", "", False),
    ):
        points = [point for _, point in readings.get(metric, {}).values()]
        if not points:
            continue
        partial |= any(point.get("partial", False) for point in points)
        value = sum(point["value"] for point in points)
        if not total:
            value /= len(points)
        if unit == "min":
            display = _minutes(value)
        elif unit == "km":
            display = f"{_number(value / 1000, 2)} km"
        else:
            display = " ".join(filter(None, (_number(value, int(unit == "%")), unit)))
        if period != "today":
            statistic = "suma" if total else "średnia dzienna"
            display += f" ({statistic}, dni z danymi: {len(points)})"
        lines.append(f"{label}: {display}")

    workouts = {
        (item["start"], item["end"]): item["minutes"]
        for item in payload["workouts"]
        if item["end"] and item["minutes"] is not None
    }
    if workouts:
        lines.append(f"Treningi w zestawieniu: {len(workouts)}, {_minutes(sum(workouts.values()))}")
    if len(lines) == 1:
        lines.append("Brak zapisanych danych w tym zakresie.")
    if partial:
        lines.append("Część wartości obejmuje niepełną dobę lub niepełną próbkę.")
    zone = ZoneInfo(payload["timezone"])
    for key, label in (
        ("last_measurement_at", "Ostatni pomiar w bazie"),
        ("last_synced_at", "Ostatnia synchronizacja"),
    ):
        if timestamp := payload[key]:
            local = datetime.fromisoformat(timestamp).astimezone(zone)
            lines.append(f"{label}: {local:%d.%m.%Y %H:%M}.")
    return "\n".join(lines)
