export const weatherKinds = ["weather", "air", "astronomy"] as const;
export type WeatherKind = (typeof weatherKinds)[number];
export const weatherPeriods = ["24h", "7d", "30d", "90d", "all"] as const;
export type WeatherPeriod = (typeof weatherPeriods)[number];
export type WeatherStatus = "empty" | "refreshing" | "ready" | "partial" | "error";
export type WeatherValue = number | string | null;
export type WeatherSample = {
  kind: WeatherKind;
  source: string;
  time: string;
  fetched_at?: string;
  values: Record<string, WeatherValue>;
  units: Record<string, string>;
};

export type WeatherResponse = {
  location: { name: string; latitude: number; longitude: number; timezone: string };
  updated_at: string | null;
  status: WeatherStatus;
  granularity: "hour" | "day";
  samples: WeatherSample[];
  latest: WeatherSample[];
};

const messages = {
  pl: {
    tab: "Warunki zewnętrzne", shortTab: "Pogoda", current: "Bieżące warunki", history: "Historia",
    weather: "Pogoda", air: "Jakość powietrza", astronomy: "Słońce i Księżyc",
    range: "Okres", day: "Wybrany dzień", metric: "Parametr", updated: "Ostatni odczyt",
    time: "Czas", source: "Źródło", value: "Wartość", noValue: "Brak danych",
    empty: "Brak zapisów w wybranym okresie.", loading: "Wczytywanie danych…", refreshing: "Odświeżanie danych…",
    unavailable: "Nie można odczytać danych pogodowych.",
    stale: "Odświeżenie nie powiodło się. Pokazujemy ostatni zapis.",
    partial: "Część źródeł jest niedostępna.", denied: "Ten widok wymaga dostępu operatora Smart Life.",
    daily: "Podsumowanie dobowe", hourly: "Dane godzinowe", details: "Tabela danych", more: "Pokaż więcej",
    daysWithData: "Dni z danymi", hoursWithData: "Godziny z danymi",
    modeled: "Dane modelowe", phases: ["Nów", "Sierp przybywający", "Pierwsza kwadra",
      "Księżyc garbaty przybywający", "Pełnia", "Księżyc garbaty ubywający", "Ostatnia kwadra", "Sierp ubywający"],
    periods: { "24h": "24 godziny", "7d": "7 dni", "30d": "30 dni", "90d": "90 dni", all: "Całość" },
  },
  en: {
    tab: "Outdoor conditions", shortTab: "Weather", current: "Current conditions", history: "History",
    weather: "Weather", air: "Air quality", astronomy: "Sun and Moon",
    range: "Period", day: "Selected day", metric: "Metric", updated: "Last update",
    time: "Time", source: "Source", value: "Value", noValue: "No data",
    empty: "No records for the selected period.", loading: "Loading data…", refreshing: "Refreshing data…",
    unavailable: "Weather data could not be read.",
    stale: "The refresh failed. Showing the latest saved data.",
    partial: "Some sources are unavailable.", denied: "This view requires Smart Life operator access.",
    daily: "Daily summary", hourly: "Hourly data", details: "Data table", more: "Show more",
    daysWithData: "Days with data", hoursWithData: "Hours with data",
    modeled: "Modelled data", phases: ["New moon", "Waxing crescent", "First quarter",
      "Waxing gibbous", "Full moon", "Waning gibbous", "Last quarter", "Waning crescent"],
    periods: { "24h": "24 hours", "7d": "7 days", "30d": "30 days", "90d": "90 days", all: "All time" },
  },
  de: {
    tab: "Außenbedingungen", shortTab: "Wetter", current: "Aktuelle Bedingungen", history: "Verlauf",
    weather: "Wetter", air: "Luftqualität", astronomy: "Sonne und Mond",
    range: "Zeitraum", day: "Ausgewählter Tag", metric: "Messgröße", updated: "Letzte Aktualisierung",
    time: "Zeit", source: "Quelle", value: "Wert", noValue: "Keine Daten",
    empty: "Keine Daten für den ausgewählten Zeitraum.", loading: "Daten werden geladen…",
    refreshing: "Daten werden aktualisiert…", unavailable: "Wetterdaten konnten nicht gelesen werden.",
    stale: "Aktualisierung fehlgeschlagen. Der letzte gespeicherte Stand wird angezeigt.",
    partial: "Einige Quellen sind nicht verfügbar.", denied: "Diese Ansicht erfordert Smart-Life-Operator-Zugriff.",
    daily: "Tagesübersicht", hourly: "Stundenwerte", details: "Datentabelle", more: "Mehr anzeigen",
    daysWithData: "Tage mit Daten", hoursWithData: "Stunden mit Daten",
    modeled: "Modelldaten", phases: ["Neumond", "Zunehmende Sichel", "Erstes Viertel",
      "Zunehmender Mond", "Vollmond", "Abnehmender Mond", "Letztes Viertel", "Abnehmende Sichel"],
    periods: { "24h": "24 Stunden", "7d": "7 Tage", "30d": "30 Tage", "90d": "90 Tage", all: "Gesamter Zeitraum" },
  },
};

export function weatherCopy(language: string) {
  return messages[language as keyof typeof messages] ?? messages.en;
}
export type WeatherCopy = ReturnType<typeof weatherCopy>;

const metrics: Record<string, [string, string, string]> = {
  temperature_2m: ["Temperatura", "Temperature", "Temperatur"],
  apparent_temperature: ["Temperatura odczuwalna", "Feels like", "Gefühlte Temperatur"],
  relative_humidity_2m: ["Wilgotność", "Humidity", "Luftfeuchte"],
  dew_point_2m: ["Punkt rosy", "Dew point", "Taupunkt"],
  pressure_msl: ["Ciśnienie na poziomie morza", "Sea-level pressure", "Luftdruck auf Meereshöhe"],
  surface_pressure: ["Ciśnienie przy gruncie", "Surface pressure", "Bodendruck"],
  precipitation: ["Opad", "Precipitation", "Niederschlag"],
  rain: ["Deszcz", "Rain", "Regen"],
  showers: ["Przelotny opad", "Showers", "Schauer"],
  snowfall: ["Opad śniegu", "Snowfall", "Schneefall"],
  snow_depth: ["Pokrywa śnieżna", "Snow depth", "Schneehöhe"],
  wind_speed_10m: ["Wiatr", "Wind speed", "Windgeschwindigkeit"],
  wind_direction_10m: ["Kierunek wiatru", "Wind direction", "Windrichtung"],
  wind_gusts_10m: ["Porywy wiatru", "Wind gusts", "Windböen"],
  cloud_cover: ["Zachmurzenie", "Cloud cover", "Bewölkung"],
  cloud_cover_low: ["Niskie chmury", "Low clouds", "Tiefe Wolken"],
  cloud_cover_mid: ["Średnie chmury", "Mid-level clouds", "Mittelhohe Wolken"],
  cloud_cover_high: ["Wysokie chmury", "High clouds", "Hohe Wolken"],
  visibility: ["Widoczność", "Visibility", "Sichtweite"],
  uv_index: ["Indeks UV", "UV index", "UV-Index"],
  uv_index_clear_sky: ["UV przy bezchmurnym niebie", "Clear-sky UV", "UV bei klarem Himmel"],
  shortwave_radiation: ["Promieniowanie całkowite", "Global solar radiation", "Globalstrahlung"],
  direct_radiation: ["Promieniowanie bezpośrednie", "Direct radiation", "Direktstrahlung"],
  diffuse_radiation: ["Promieniowanie rozproszone", "Diffuse radiation", "Diffusstrahlung"],
  sunshine_duration: ["Czas nasłonecznienia", "Sunshine duration", "Sonnenscheindauer"],
  weather_code: ["Kod pogody", "Weather code", "Wettercode"],
  pm2_5: ["PM2.5", "PM2.5", "PM2,5"],
  pm10: ["PM10", "PM10", "PM10"],
  nitrogen_dioxide: ["Dwutlenek azotu (NO₂)", "Nitrogen dioxide (NO₂)", "Stickstoffdioxid (NO₂)"],
  ozone: ["Ozon (O₃)", "Ozone (O₃)", "Ozon (O₃)"],
  european_aqi: ["Europejski indeks jakości powietrza", "European Air Quality Index", "Europäischer Luftqualitätsindex"],
  alder_pollen: ["Pyłki olchy", "Alder pollen", "Erlenpollen"],
  birch_pollen: ["Pyłki brzozy", "Birch pollen", "Birkenpollen"],
  grass_pollen: ["Pyłki traw", "Grass pollen", "Gräserpollen"],
  mugwort_pollen: ["Pyłki bylicy", "Mugwort pollen", "Beifußpollen"],
  ragweed_pollen: ["Pyłki ambrozji", "Ragweed pollen", "Ambrosiapollen"],
  olive_pollen: ["Pyłki oliwki", "Olive pollen", "Olivenpollen"],
  sunrise: ["Wschód Słońca", "Sunrise", "Sonnenaufgang"],
  sunset: ["Zachód Słońca", "Sunset", "Sonnenuntergang"],
  daylight_duration: ["Długość dnia", "Daylight duration", "Tageslänge"],
  moonrise: ["Wschód Księżyca", "Moonrise", "Mondaufgang"],
  moonset: ["Zachód Księżyca", "Moonset", "Monduntergang"],
  moon_phase: ["Faza Księżyca", "Moon phase", "Mondphase"],
};

const sources: Record<string, string> = {
  open_meteo: "Open-Meteo",
  open_meteo_ifs: "Open-Meteo · ECMWF IFS",
  cams_europe: "Open-Meteo · CAMS",
};

const events = new Set(["sunrise", "sunset", "moonrise", "moonset"]);

export function weatherMetricName(field: string, language: string) {
  const index = language === "pl" ? 0 : language === "de" ? 2 : 1;
  return metrics[field]?.[index] ?? field.replaceAll("_", " ");
}

export function weatherSourceName(source: string) {
  return sources[source] ?? source;
}

export function weatherFields(rows: WeatherSample[]) {
  const fields = new Set(rows.flatMap(row => Object.keys(row.values)));
  const known = Object.keys(metrics).filter(field => fields.delete(field));
  return [...known, ...fields];
}

export function weatherDate(time: string, language: string, timezone: string, short = false) {
  const day = time.length === 10;
  const timestamp = Date.parse(day ? time + "T12:00:00Z" : time);
  if (!Number.isFinite(timestamp)) return time;
  const options: Intl.DateTimeFormatOptions = day
    ? { dateStyle: short ? "short" : "medium" }
    : { day: "numeric", month: short ? "numeric" : "short", year: "numeric",
      hour: "2-digit", minute: "2-digit", timeZoneName: "shortOffset" };
  return new Intl.DateTimeFormat(language, { ...options, timeZone: timezone }).format(timestamp);
}

export function localWeatherDay(time: number, timezone: string) {
  const parts = new Intl.DateTimeFormat("en", {
    timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(time);
  return ["year", "month", "day"].map(type => parts.find(part => part.type === type)?.value).join("-");
}

export function formatWeatherValue(
  value: WeatherValue, unit: string, field: string, language: string, timezone: string,
) {
  const copy = weatherCopy(language);
  if (value === null) return copy.noValue;
  if (typeof value === "string") {
    const timestamp = Date.parse(value);
    return events.has(field) && Number.isFinite(timestamp)
      ? new Intl.DateTimeFormat(language, { timeZone: timezone, hour: "2-digit", minute: "2-digit" }).format(timestamp)
      : value;
  }
  if (field === "moon_phase" && value >= 0 && value <= 1) return copy.phases[Math.round(value * 8) % 8];
  const number = new Intl.NumberFormat(language, { maximumFractionDigits: 2 });
  if (unit === "s" && (field === "daylight_duration" || field === "sunshine_duration")) {
    const minutes = Math.round(value / 60);
    return minutes < 60 ? number.format(minutes) + " min" :
      number.format(Math.floor(minutes / 60)) + " h " + number.format(minutes % 60) + " min";
  }
  return number.format(value) + (unit && unit !== "wmo code" && unit !== "dimensionless" ? " " + unit : "");
}

export function weatherMetricRows(rows: WeatherSample[], field: string) {
  return rows.filter(row => Object.hasOwn(row.values, field)).sort((a, b) => b.time.localeCompare(a.time));
}
