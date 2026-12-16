"""Deterministic chat and voice commands for configured Smart Life devices."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from fastapi import HTTPException
from pydantic import ValidationError
from venom_core.services.conversation_providers import ConversationContext

from .activity_summary import summarize_activity
from .api import activity, smart_home, smart_tv
from .conversation_devices import change_device, describe_device, matches_device, normalize

_PREFIX = re.compile(r"^/dom(?:\s+|$)", re.IGNORECASE)
_WATCH = re.compile(
    r"(?:zegarek|dane z zegarka|aktywnosc|podsumuj aktywnosc)"
    r"(?: (?:za |z )?(?:ostatnie |ostatnich )?(dzis|dzisiaj|7 dni|30 dni|7d|30d))?"
)
_READ = {
    "state": r"(?:stan|odczyty|szczegoly) (?P<name>.+)",
    "features": r"(?:mozliwosci|co moze) (?P<name>.+)",
}
_WRITES = {
    "scene": r"(?:wlacz|uruchom|aktywuj) scene (?P<name>.+)",
    "brightness": (
        r"(?:ustaw )?jasnosc (?P<name>.+?) "
        r"(?:(?:na )?(?P<value>\d{1,3})|na (?P<words>[a-z ]{1,48}))"
        r" ?(?:%|procent(?:y)?)"
    ),
    "temperature": (
        r"(?:ustaw )?temperatur[ae] (?:barwowa )?(?P<name>.+?) "
        r"(?:(?:na )?(?P<value>\d{1,5})|na (?P<words>[a-z ]{1,64}))"
        r" ?(?:k|kelwin(?:y|ow)?)"
    ),
    "color": r"(?:ustaw )?kolor (?P<name>.+?) na (?P<value>.+)",
    "effect": r"(?:ustaw )?efekt (?P<name>.+?) na (?P<value>.+)",
    "mode": r"(?:ustaw )?tryb (?P<name>.+?) na (?P<value>.+)",
    "app": r"(?:uruchom|otworz) aplikacje (?P<value>.+?) na (?P<name>.+)",
    "music": r"(?:uruchom|odtworz) muzyke na (?P<name>.+)",
    "remote": r"pilot (?P<name>.+?) (?P<value>gora|dol|lewo|prawo|ok|wstecz|home)",
    "vacuum": r"(?P<value>uruchom|wznow|wstrzymaj|zatrzymaj|odeslij) (?P<name>.+?)(?: do bazy)?",
    "volume": r"(?P<value>poglosnij|scisz) (?P<name>.+)",
    "mute": r"(?P<value>wycisz|odcisz) (?P<name>.+)",
    "on": r"(?:wlacz|zapal) (?P<name>.+)",
    "off": r"(?:wylacz|zgas) (?P<name>.+)",
}
_HELP = (
    "Użyj np. „/dom urządzenia”, „/dom możliwości Lampka”, „/dom stan Odkurzacz”, "
    "„/dom włącz lampkę” albo „/dom zegarek 7 dni”."
)
_ERRORS = {
    "not_configured": "Smart Life nie ma gotowej konfiguracji Home Assistanta.",
    "mutation_disabled": "W tym środowisku sterowanie domem jest wyłączone.",
    "power_not_allowed": "To urządzenie nie ma włączonego sterowania zasilaniem.",
    "power_action_unsupported": "To urządzenie nie obsługuje tej zmiany zasilania.",
    "device_unavailable": "Urządzenie jest teraz niedostępne w Home Assistancie.",
    "vacuum_mode_unavailable": "W tym stanie nie można zmienić trybu odkurzacza.",
    "vacuum_action_unsupported": "Ta czynność nie jest dostępna w bieżącym stanie odkurzacza.",
    "light_setting_unsupported": "To ustawienie światła jest niedostępne lub poza zakresem.",
    "invalid_color": "Podaj nazwę koloru, zapis #RRGGBB albo trzy liczby RGB od 0 do 255.",
    "invalid_number": "Podaj jedną liczbę, np. 40 procent albo 3000 kelwinów.",
    "activity_data_unavailable": "Nie udało się odczytać danych aktywności.",
    "scene_not_allowed": "Ta scena wykorzystuje urządzenia bez dostępu do sterowania.",
    "scene_unavailable": "Scena jest teraz niedostępna w Home Assistancie.",
    "operation_unsupported": "To urządzenie nie obsługuje tego ustawienia.",
}


@dataclass(frozen=True, slots=True)
class Command:
    kind: str
    name: str = ""
    value: str = ""


def _parse(text: str) -> tuple[bool, Command | None]:
    text = text.strip()
    prefix = _PREFIX.match(text)
    if prefix:
        text = text[prefix.end() :]
    if len(text) > 256:
        return bool(prefix), None
    body = text.rstrip(".!?")
    normalized = re.sub(r"^prosze,? ", "", normalize(body))
    return bool(prefix), _parse_command(normalized, question="?" in text[len(body) :])


def _parse_command(text: str, *, question: bool) -> Command | None:
    if text in {"smart tv", "co obejrzec", "co dzis obejrzec", "co warto dzisiaj obejrzec"}:
        return Command("smart_tv")
    if watch := _WATCH.fullmatch(text):
        period = watch[1] or ""
        days = {"7 dni": "7d", "7d": "7d", "30 dni": "30d", "30d": "30d"}
        return Command("watch", value=days.get(period, "today"))
    if text in {"urzadzenia", "lista urzadzen", "sceny"}:
        return Command("scenes" if text == "sceny" else "catalog")
    if state := re.fullmatch(
        r"czy (.+?) (?:jest )?(?:swieci|wlaczon[aye]|wylaczon[aye]|sprzata)", text
    ):
        return Command("state", name=state[1])
    rules = _READ if question else _READ | _WRITES
    for kind, pattern in rules.items():
        if match := re.fullmatch(pattern, text):
            args = match.groupdict(default="")
            value = (args.get("value") or args.get("words") or "").strip()
            return Command(kind, name=args["name"], value=value)
    return None


def _matching_scenes(config: smart_home.SmartHomeConfig, name: str) -> list[tuple[str, str]]:
    return [
        (row.id, scene.name) for row, scene in smart_home.configured_scenes(config)
        if normalize(scene.name) == name
    ]


async def _watch_summary(period: str) -> str:
    if not activity.activity_enabled():
        return "Aktywność z zegarka jest wyłączona w Smart Life."
    payload = await asyncio.to_thread(activity.load_activity, period)
    return summarize_activity(payload)


async def _handle_command(command: Command) -> str:
    if command.kind == "smart_tv":
        data = await asyncio.to_thread(smart_tv.state)
        names = {p["id"]: p["name"] for p in data["providers"]}
        picks = [
            t["title"] + " (" + ", ".join(dict.fromkeys(
                names.get(o["provider_id"], "VOD") for o in t["offers"]
            )) + ")" for t in data["recommendations"]
        ]
        if not picks:
            return "Brak propozycji. Sprawdź platformy i odśwież katalog w Smart TV."
        return "Dla Ciebie w Smart TV\n" + "\n".join(picks)
    if command.kind == "watch":
        return await _watch_summary(command.value)
    if command.kind in {"catalog", "scenes"}:
        config = smart_home.load_device_config()
        if command.kind == "scenes":
            names = ", ".join(
                scene.name for _, scene in smart_home.configured_scenes(config)
            )
            return f"Sceny w panelu: {names}." if names else "Brak skonfigurowanych scen."
        names = ", ".join(device.name for device in config.devices)
        return f"Urządzenia w panelu: {names}.\nUżyj „/dom stan” lub „/dom możliwości” i nazwy."
    if command.kind == "scene":
        config = smart_home.load_device_config()
        scenes = _matching_scenes(config, command.name)
        if len(scenes) != 1:
            return "Podaj jednoznaczną nazwę sceny z panelu."
        scene_id, name = scenes[0]
        result = await smart_home.run_scene(scene_id)
        if result.get("confirmed") is False:
            return (
                f"Polecenie sceny „{name}” przyjęte. "
                "Nie udało się potwierdzić stanu wszystkich świateł."
            )
        return f"Home Assistant przyjął polecenie uruchomienia sceny „{name}”."
    config, token = smart_home.load_config()
    matches = [device for device in config.devices if matches_device(device, command.name)]
    if not matches:
        return "Nie ma takiej nazwy w Smart Life. Podaj nazwę urządzenia z panelu."
    if len(matches) > 1:
        return "Ta nazwa pasuje do kilku urządzeń. Podaj jednoznaczną nazwę z panelu."
    device = matches[0]
    if command.kind in {"state", "features"}:
        return await describe_device(device, token, capabilities=command.kind == "features")
    return await change_device(device, token, command.kind, command.value)


class SmartLifeConversation:
    supports_direct = True

    def accepts(self, text: str, _context: ConversationContext) -> bool:
        explicit, command = _parse(text)
        if explicit:
            return True
        if command is None:
            return False
        if command.kind in {"watch", "catalog", "scenes", "smart_tv"}:
            return True
        try:
            config = smart_home.load_device_config()
            if command.kind == "scene":
                return bool(_matching_scenes(config, command.name))
        except HTTPException:
            return False
        return any(matches_device(device, command.name) for device in config.devices)

    async def handle(self, text: str, context: ConversationContext) -> str | None:
        explicit, command = _parse(text)
        if not getattr(context, "operator_access", False):
            return "Sterowanie i odczyt Smart Life są dostępne z zaufanego panelu operatora."
        if command is None:
            return _HELP if explicit else None
        try:
            return await _handle_command(command)
        except ValidationError:
            return "Wartość jest poza dozwolonym zakresem. Sprawdź możliwości urządzenia."
        except HTTPException as error:
            if isinstance(error.detail, dict):
                options = error.detail.get("options", [])
                if options:
                    return "Wybierz jedną z dostępnych opcji: " + ", ".join(options) + "."
                return "Urządzenie nie udostępnia teraz tego ustawienia."
            detail = error.detail if isinstance(error.detail, str) else ""
            return _ERRORS.get(detail, "Home Assistant nie udostępnił wyniku tej operacji.")


def create_provider(_app: object) -> SmartLifeConversation:
    return SmartLifeConversation()
