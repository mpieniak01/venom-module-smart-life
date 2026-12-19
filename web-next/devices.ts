export type Light = {
  brightness_supported: boolean;
  rgb_supported: boolean;
  effect?: string | null;
  effects?: string[];
  min_kelvin: number | null;
  max_kelvin: number | null;
  brightness: number | null;
  brightness_pct: number | null;
  member_brightness: Record<string, number | null>;
  rgb: [number, number, number] | null;
  kelvin: number | null;
};

export type Metric = "pm25" | "filter_life" | "filter_used" | "filter_left";
export type VacuumAction = "start" | "pause" | "stop" | "return_to_base";
export type RemoteKey = "up" | "down" | "left" | "right" | "ok" | "back" | "home";
export type Device = {
  entity_id: string;
  name: string;
  state: string;
  power_control: boolean;
  device_type?: "camera" | "outlet" | null;
  camera_controls?: boolean;
  camera_live?: boolean;
  vacuum_actions?: VacuumAction[];
  vacuum_mode?: { mode: string | null; options: string[] } | null;
  energy_history?: boolean;
  light?: Light | null;
  television?: {
    power?: { state: "on" | "off" | null; can_turn_on: boolean; can_turn_off: boolean };
    ambilight?: string | null;
    remote?: boolean | null;
    volume_step: boolean;
    muted: boolean | null;
    apps: string[];
    music: boolean;
    youtube_link?: boolean;
  } | null;
  purifier?: {
    mode: string | null;
    options: string[];
    speed?: { level: number | null; min: number; max: number; rpm: number | null } | null;
    measurements: Partial<Record<Metric, { state: string; unit: string | null }>>;
  } | null;
};
export type PowerResult = { device: Device; confirmed: boolean; accepted?: boolean };
export type LightSetting =
  | { kind: "brightness_raw"; value: number }
  | { kind: "temperature"; value: number }
  | { kind: "effect"; value: string }
  | { kind: "rgb"; value: [number, number, number] };
type TelevisionCommand =
  | { action: "volume_up" | "volume_down" | "music" }
  | { action: "mute"; muted: boolean }
  | { action: "app"; option: string }
  | { action: "remote"; key: RemoteKey }
  | { action: "youtube_link"; url: string };
export type DeviceCommand =
  | { endpoint: "power"; data: { state: "on" | "off" } }
  | { endpoint: "light"; data: LightSetting }
  | { endpoint: "purifier-mode" | "vacuum-mode"; data: { mode: string } }
  | { endpoint: "purifier-level"; data: { level: number } }
  | { endpoint: "vacuum"; data: { action: VacuumAction } }
  | { endpoint: "television"; data: TelevisionCommand };

export const api = "/api/v1/smart-home";

export const detailsCopy = {
  pl: {
    cleaningMode: "Tryb sprzątania", detected: "Wykryto", dailyEnergy: "Zużycie dobowe",
    noDailyEnergy: "Brak dobowych statystyk energii w tym okresie.",
    scenes: { tab: "Sceny", loading: "Pobieram sceny…", empty: "Brak skonfigurowanych scen.",
      guide: "Kafelek uruchamia scenę, a strzałka pokazuje jej działanie.", details: "Szczegóły sceny", refresh: "Odśwież sceny", activate: "Uruchom scenę",
      effects: "Ustawienia po uruchomieniu", on: "Włączy", off: "Wyłączy", unavailable: "Scena niedostępna",
      noPreview: "Brak podglądu ustawień dla tej sceny.",
      sending: "Uruchamiam scenę…", accepted: "Home Assistant przyjął polecenie sceny.",
      loadError: "Nie udało się odczytać scen.", actionError: "Nie udało się uruchomić sceny." },
    moreInfo: { title: "Szczegóły urządzenia", loading: "Pobieram odczyty…", error: "Nie udało się odczytać szczegółów.",
      lastChanged: "Ostatnia zmiana stanu", lastUpdated: "Ostatnia aktualizacja", colorMode: "Tryb koloru",
      effect: "Efekt światła", temperatureRange: "Zakres temperatury",
      values: { Charging: "Ładuje się", Vacuuming: "Odkurzanie", "No Faults": "Brak błędów", Color: "Kolor" } },
    remote: { title: "Pilot TV", keyboard: "Klawiatura: strzałki, Enter i Esc.",
      key: { up: "W górę", down: "W dół", left: "W lewo", right: "W prawo", ok: "OK",
        back: "Wstecz", home: "Home" } },
    television: { up: "Głośniej", down: "Ciszej", mute: "Wycisz", unmute: "Wyłącz wyciszenie",
      apps: "Aplikacja TV", choose: "Wybierz aplikację", launch: "Uruchom",
      launching: "Uruchamiam aplikację…", launched: "Home Assistant przyjął polecenie.",
      launchFailed: "Nie udało się uruchomić aplikacji. Możesz otworzyć ją pilotem.",
      music: "Włącz muzykę z YouTube",
      youtube: { title: "Odtwórz link YouTube", label: "Link do filmu lub transmisji",
        play: "Odtwórz", sending: "Wysyłam link do telewizora…",
        sent: "Home Assistant przyjął link.",
        failed: "Nie udało się odtworzyć. Sprawdź link do filmu lub transmisji YouTube." } },
    power: "Zasilanie", resume: "Wznów sprzątanie",
    vacuumMap: { active: "Aktywna mapa", rooms: "Pomieszczenia", backups: "Kopie zapasowe", plan: "Odnośnik do mapy", route: "Odnośnik do trasy", available: "Dostępny", missing: "Brak danych" },
    vacuum: { start: "Rozpocznij sprzątanie", pause: "Wstrzymaj", stop: "Zatrzymaj", return_to_base: "Wróć do bazy" },
    devices: "Urządzenia", history: "Historia", device: "Urządzenie", range: "Zakres",
    day: "24 godziny", week: "7 dni", reading: "Pobieram historię…", empty: "Brak zapisów w tym okresie.",
    failed: "Nie udało się odczytać historii.", choose: "Wybierz urządzenie.", time: "Czas",
    value: "Wartość", measure: "Pomiar", state: "Stan", mode: "Tryb pracy", customColor: "Własny kolor", cameraStatus: "Praca kamery",
    purifierSpeed: { level: "Poziom nawiewu", rpm: "Aktualne obroty", unit: "obr./min" },
    brightness: "Jasność", color: "Kolor", temperature: "Temperatura barwowa", unavailable: "Niedostępne",
    pending: "Zmiana w toku…", chart: "Trend PM2.5", lightActivity: "Aktywność światła", retry: "Ponów",
    metrics: { pm25: "PM2.5", filter_life: "Pozostało filtra",
      filter_used: "Czas użycia filtra", filter_left: "Pozostały czas pracy filtra" },
    modes: { Auto: "Automatyczny", Sleep: "Nocny", Manual: "Ręczny", Day: "Dzień", Color: "Kolor",
      Vacuuming: "Odkurzanie", Mopping: "Mopowanie", "Vacuuming & Mopping": "Odkurzanie i mopowanie",
      "Vacuuming before mopping": "Odkurzanie przed mopowaniem" },
  },
  en: {
    cleaningMode: "Cleaning mode", detected: "Detected", dailyEnergy: "Daily energy",
    noDailyEnergy: "No daily energy statistics in this range.",
    scenes: { tab: "Scenes", loading: "Loading scenes…", empty: "No scenes configured.",
      guide: "Tap a card to activate the scene, or use the arrow to see what changes.", details: "Scene details", refresh: "Refresh scenes", activate: "Activate scene",
      effects: "Settings after activation", on: "Turns on", off: "Turns off", unavailable: "Scene unavailable",
      noPreview: "No settings preview for this scene.",
      sending: "Activating scene…", accepted: "Home Assistant accepted the scene command.",
      loadError: "Could not load scenes.", actionError: "Could not activate the scene." },
    moreInfo: { title: "Device details", loading: "Loading readings…", error: "Device details could not be loaded.",
      lastChanged: "Last state change", lastUpdated: "Last updated", colorMode: "Color mode",
      effect: "Light effect", temperatureRange: "Temperature range",
      values: { Charging: "Charging", Vacuuming: "Vacuuming", "No Faults": "No faults", Color: "Color" } },
    remote: { title: "TV remote", keyboard: "Keyboard: arrow keys, Enter and Esc.",
      key: { up: "Up", down: "Down", left: "Left", right: "Right", ok: "OK",
        back: "Back", home: "Home" } },
    television: { up: "Volume up", down: "Volume down", mute: "Mute", unmute: "Unmute",
      apps: "TV app", choose: "Choose an app", launch: "Open",
      launching: "Opening the app…", launched: "Home Assistant accepted the command.",
      launchFailed: "The app did not open. You can open it with the remote.",
      music: "Play music from YouTube",
      youtube: { title: "Play a YouTube link", label: "Video or live stream link",
        play: "Play", sending: "Sending the link to the TV…",
        sent: "Home Assistant accepted the link.",
        failed: "Unable to play. Check the YouTube video or live stream link." } },
    power: "Power", resume: "Resume cleaning",
    vacuumMap: { active: "Active map", rooms: "Rooms", backups: "Backups", plan: "Map reference", route: "Route reference", available: "Available", missing: "No data" },
    vacuum: { start: "Start cleaning", pause: "Pause", stop: "Stop", return_to_base: "Return to dock" },
    devices: "Devices", history: "History", device: "Device", range: "Range",
    day: "24 hours", week: "7 days", reading: "Loading history…", empty: "No records in this range.",
    failed: "History could not be loaded.", choose: "Choose a device.", time: "Time",
    value: "Value", measure: "Reading", state: "State", mode: "Mode", customColor: "Custom color", cameraStatus: "Camera operation",
    purifierSpeed: { level: "Fan level", rpm: "Current fan speed", unit: "rpm" },
    brightness: "Brightness", color: "Color", temperature: "Color temperature", unavailable: "Unavailable",
    pending: "Applying…", chart: "PM2.5 trend", lightActivity: "Light activity", retry: "Retry",
    metrics: { pm25: "PM2.5", filter_life: "Filter life",
      filter_used: "Filter usage", filter_left: "Filter time remaining" },
    modes: { Auto: "Auto", Sleep: "Sleep", Manual: "Manual" },
  },
  de: {
    cleaningMode: "Reinigungsmodus", detected: "Erkannt", dailyEnergy: "Täglicher Verbrauch",
    noDailyEnergy: "Keine täglichen Energiestatistiken in diesem Zeitraum.",
    scenes: { tab: "Szenen", loading: "Szenen werden geladen…", empty: "Keine Szenen konfiguriert.",
      guide: "Tippe auf die Karte zum Aktivieren oder auf den Pfeil für Details.", details: "Szenendetails", refresh: "Szenen aktualisieren", activate: "Szene aktivieren",
      effects: "Einstellungen nach der Aktivierung", on: "Schaltet ein", off: "Schaltet aus", unavailable: "Szene nicht verfügbar",
      noPreview: "Für diese Szene ist keine Vorschau verfügbar.",
      sending: "Szene wird aktiviert…", accepted: "Home Assistant hat den Szenenbefehl angenommen.",
      loadError: "Szenen konnten nicht geladen werden.", actionError: "Szene konnte nicht aktiviert werden." },
    moreInfo: { title: "Gerätedetails", loading: "Messwerte werden geladen…", error: "Gerätedetails konnten nicht geladen werden.",
      lastChanged: "Letzte Zustandsänderung", lastUpdated: "Letzte Aktualisierung", colorMode: "Farbmodus",
      effect: "Lichteffekt", temperatureRange: "Temperaturbereich",
      values: { Charging: "Wird geladen", Vacuuming: "Saugen", "No Faults": "Keine Fehler", Color: "Farbe" } },
    remote: { title: "TV-Fernbedienung", keyboard: "Tastatur: Pfeiltasten, Enter und Esc.",
      key: { up: "Nach oben", down: "Nach unten", left: "Nach links", right: "Nach rechts",
        ok: "OK", back: "Zurück", home: "Home" } },
    television: { up: "Lauter", down: "Leiser", mute: "Stummschalten", unmute: "Ton einschalten",
      apps: "TV-App", choose: "App auswählen", launch: "Öffnen",
      launching: "App wird geöffnet…", launched: "Home Assistant hat den Befehl angenommen.",
      launchFailed: "Die App konnte nicht geöffnet werden. Öffne sie mit der Fernbedienung.",
      music: "Musik von YouTube abspielen",
      youtube: { title: "YouTube-Link abspielen", label: "Link zum Video oder Livestream",
        play: "Abspielen", sending: "Link wird an den Fernseher gesendet…",
        sent: "Home Assistant hat den Link angenommen.",
        failed: "Wiedergabe fehlgeschlagen. Prüfe den Link zum YouTube-Video oder Livestream." } },
    power: "Strom", resume: "Reinigung fortsetzen",
    vacuumMap: { active: "Aktive Karte", rooms: "Räume", backups: "Sicherungen", plan: "Kartenverweis", route: "Routenverweis", available: "Verfügbar", missing: "Keine Daten" },
    vacuum: { start: "Reinigung starten", pause: "Pausieren", stop: "Anhalten", return_to_base: "Zur Ladestation" },
    devices: "Geräte", history: "Verlauf", device: "Gerät", range: "Zeitraum",
    day: "24 Stunden", week: "7 Tage", reading: "Verlauf wird geladen…", empty: "Keine Einträge im Zeitraum.",
    failed: "Der Verlauf konnte nicht geladen werden.", choose: "Gerät auswählen.", time: "Zeit",
    value: "Wert", measure: "Messwert", state: "Zustand", mode: "Modus", customColor: "Eigene Farbe", cameraStatus: "Kamerabetrieb",
    purifierSpeed: { level: "Lüfterstufe", rpm: "Aktuelle Drehzahl", unit: "U/min" },
    brightness: "Helligkeit", color: "Farbe", temperature: "Farbtemperatur", unavailable: "Nicht verfügbar",
    pending: "Wird angewendet…", chart: "PM2.5-Verlauf", lightActivity: "Lichtaktivität", retry: "Erneut versuchen",
    metrics: { pm25: "PM2.5", filter_life: "Filterlebensdauer",
      filter_used: "Filternutzung", filter_left: "Verbleibende Filterzeit" },
    modes: { Auto: "Automatisch", Sleep: "Nacht", Manual: "Manuell", Day: "Tag", Color: "Farbe",
      Vacuuming: "Saugen", Mopping: "Wischen", "Vacuuming & Mopping": "Saugen und wischen",
      "Vacuuming before mopping": "Vor dem Wischen saugen" },
  },
};

export type DetailsCopy = (typeof detailsCopy)[keyof typeof detailsCopy];
export function brightnessPercent(level: number) {
  if (level === 0 || level === 255) return level === 255 ? 100 : 0;
  return Math.max(1, Math.min(99, Math.round(level * 100 / 255)));
}

export function displayMode(mode: string, copy: DetailsCopy) {
  return (copy.modes as Record<string, string>)[mode] ?? mode;
}
