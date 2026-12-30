export const activityPeriods = ["24h", "7d", "30d", "90d", "all"] as const;
export type ActivityPeriod = (typeof activityPeriods)[number];
export type ActivityDayAxis = { start: number; end: number; ticks: number[] };

export function activityDayAxis(end: number, timezone: string): ActivityDayAxis {
  const hour = 3_600_000;
  const minute = 60_000;
  const start = end - 24 * hour;
  const clock = new Intl.DateTimeFormat("en-GB", {
    timeZone: timezone, hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
  const marks = new Set(["00:00", "06:00", "12:00", "18:00"]);
  const ticks: number[] = [];
  for (let at = Math.ceil(start / minute) * minute; at <= end; at += minute) {
    if (marks.has(clock.format(at))) ticks.push(at);
  }
  return { start, end, ticks };
}

export type ActivitySource = "archive" | "mi_fitness" | "android" | "health_connect";
export const activitySourceFilters = ["live", "all", "archive"] as const;
export type ActivitySourceFilter = (typeof activitySourceFilters)[number];
type ActivityProvenance = { source: ActivitySource; writer?: "mi_fitness" };

export const defaultMetrics = ["steps", "distance", "sleep", "heart_rate", "spo2", "active_calories"] as const;
export const activityMetrics = [...defaultMetrics, "total_calories", "stress", "resting_heart_rate"] as const;
export type ActivityMetric = (typeof activityMetrics)[number];

export type ActivityPoint = {
  at: string;
  day: string | null;
  value: number | null;
  low?: number | null;
  high?: number | null;
  count: number;
  coverage_days?: number;
  sleep_minutes?: number[];
  partial: boolean;
};

export type ActivitySeries = ActivityProvenance & {
  metric: ActivityMetric;
  unit: string;
  synced?: boolean;
  points: ActivityPoint[];
  daily_values?: Record<string, number | null>;
  latest?: { at: string; value: number | null; partial: boolean } | null;
};

export type ActivityTotal = { value: number; unit: string; at: string | null; source?: ActivitySource };

export type SleepStage = { start: string; end: string; stage: string };

export type SleepSession = ActivityProvenance & {
  id: string;
  start: string;
  end: string;
  value: number | null;
  stages: SleepStage[];
  counted?: { end: string; minutes: number } | null;
  score?: number | null;
};

export type SyncRow = {
  key: string; metric: string | null; fields: string[]; origins: Record<string, number>;
  received: number; recognized: number; saved: number; deleted: number;
  first: string | null; last: string | null; raw_latest: string | null;
  raw: number | null; filtered: number | null; outside: number | null;
  error: boolean; denied: boolean;
};
export type SyncReport = { sequence: number; at: string; rows: SyncRow[]; truncated: boolean };

export type PhoneSync = {
  pilot?: "ok" | "partial" | "error";
  inbox?: "ok" | "idle" | "error";
  metrics?: Record<string, {
    samples: number; added: number; conflicts: number; invalid: number;
    latest: string | null; reference: number; overlap: number;
  }>;
  time: string;
  transport: "wifi" | "usb";
  state: "ok" | "offline" | "error";
  samples?: number;
  added?: number;
  conflicts?: number;
};

export type ActivityData = {
  insights?: import("./activity-insights").Insights;
  readers?: Partial<Record<"pilot" | "dashboard" | "archive", {
    at: string; samples: number; added?: number; errors?: number; conflicts?: number;
  }>>;
  phone_sync?: PhoneSync;
  sync_reports?: SyncReport[];
  period: ActivityPeriod;
  timezone: string;
  last_measurement_at: string | null;
  last_imported_at?: string | null;
  previous_heart_rate?: { at: string; period: ActivityPeriod };
  last_synced_at?: string | null;
  series: ActivitySeries[];
  today_totals?: Partial<Record<ActivityMetric, ActivityTotal>>;
  movement_today_totals?: Partial<Record<ActivityMetric, ActivityTotal>>;
  movement_series?: ActivitySeries[];
  sleep_sessions: SleepSession[];
  workouts: (ActivityProvenance & {
    start: string;
    end: string | null;
    label: string;
    minutes: number | null;
    title?: string;
    meters?: number;
    kcal?: number;
  })[];
};

const messages = {
  pl: {
    tab: "Aktywność użytkownika", shortTab: "Aktywność", range: "Zakres aktywności", loading: "Wczytywanie danych…",
    error: "Nie udało się odczytać danych aktywności.", retry: "Spróbuj ponownie",
    lastHeart: "Ostatni pomiar tętna z Health Connect",
    changeRange: "Zmień zakres na",
    empty: "Brak danych dla wybranego okresu i źródła.", latest: "Ostatni pomiar w bazie",
    synced: "Ostatnia synchronizacja z telefonu", lastRead: "Ostatni odczyt panelu", noSync: "Brak dostawy", imported: "Ostatni import",
    stale: "Błąd odświeżania. Wyświetlam dane z ostatniego udanego odczytu.",
    denied: "Ten adres panelu nie ma dostępu do danych aktywności.",
    filterSource: "Źródło aktywności", sourceFilters: { live: "Bieżące", all: "Wszystkie", archive: "Archiwum" },
    details: "Pokaż dane", time: "Czas", source: "Źródło", value: "Wartość", noValue: "Brak pomiaru",
    partial: "Niepełny okres", coverage: "Dni z danymi", combinedSources: "Archiwum i dane bieżące", combinedLiveSources: "Połączone źródła", periodTotal: "Suma okresu", periodAverage: "Średnia okresu", daySamples: "Liczba próbek",
    perMonth: "Według miesięcy", perDay: "Według dni", raw: "Odczyty", perHour: "Według godzin",
    sleepDay: "Dzień snu", lastSession: "Przebieg sesji snu", sleepNight: "Odcinek snu", workoutName: "Aktywność",
    phases: "Fazy snu", score: "Wynik snu", noStages: "Brak danych o fazach.", workouts: "Treningi",
    periods: { "24h": "Ostatnie 24 godziny", "7d": "7 dni", "30d": "30 dni", "90d": "90 dni", all: "Całość" },
    sources: { archive: "Archiwum Mi Fitness", mi_fitness: "Próbka Mi Fitness", android: "Próbka Androida", health_connect: "Health Connect" },
    dailySleep: "Suma dobowa", sleepTotal: "Dzisiaj · sen i drzemki", todayTotal: "Dzisiaj · Health Connect", todayDevice: "Dzisiaj · raport Mi Fitness", movementWarning: "Health Connect i próbki telefonu mogą różnić się od raportu Mi Fitness.", lastHour: "Ostatnia godzina z danymi",
    dailySource: "Health Connect · Sumy dobowe", liveMiFitness: "Mi Fitness · przez Health Connect",
    diagnostics: "Import i diagnostyka",
    sourceHelp: "Skąd są dane?",
    sourceHelpText: "Health Connect liczy sumy dobowe według priorytetów źródeł. Próbki i archiwum mają własne serie, także gdy obejmują ten sam dzień.",
    metrics: { steps: "Kroki", sleep: "Sen", heart_rate: "Tętno", spo2: "SpO₂",
      distance: "Dystans", active_calories: "Kalorie aktywne", total_calories: "Kalorie całkowite", stress: "Stres",
      resting_heart_rate: "Tętno spoczynkowe" },
    stages: { awake: "Czuwanie", light: "Lekki", deep: "Głęboki", rem: "REM",
      sleeping: "Sen", awake_in_bed: "Czuwanie w łóżku", out_of_bed: "Poza łóżkiem", unknown: "Nieznana faza" },
    workoutTypes: { outdoor_walking: "Spacer na zewnątrz", free_training: "Trening dowolny", walking: "Spacer", running: "Bieg", biking: "Jazda na rowerze", strength_training: "Trening siłowy" },
  },
  en: {
    tab: "User activity", shortTab: "Activity", range: "Activity range", loading: "Loading activity…",
    error: "Activity data could not be loaded.", retry: "Try again",
    lastHeart: "Last heart rate from Health Connect",
    changeRange: "Change range to",
    empty: "No data for the selected range and source.", latest: "Latest stored measurement",
    synced: "Last sync from phone", lastRead: "Last successful panel read", noSync: "No delivery yet", imported: "Latest import",
    stale: "Refresh failed. Showing data from the last successful read.",
    denied: "This panel address cannot access activity data.",
    filterSource: "Activity source", sourceFilters: { live: "Live", all: "All sources", archive: "Archive" },
    details: "Show data", time: "Time", source: "Source", value: "Value", noValue: "No measurement",
    partial: "Partial period", coverage: "Days with data", combinedSources: "Archive and live data", combinedLiveSources: "Combined sources", periodTotal: "Period total", periodAverage: "Period average", daySamples: "Sample count",
    perMonth: "By month", perDay: "By day", raw: "Readings", perHour: "By hour",
    sleepDay: "Sleep day", lastSession: "Sleep session timeline", sleepNight: "Sleep interval", workoutName: "Activity",
    phases: "Sleep stages", score: "Sleep score", noStages: "No sleep stage data.", workouts: "Workouts",
    periods: { "24h": "Last 24 hours", "7d": "7 days", "30d": "30 days", "90d": "90 days", all: "All time" },
    sources: { archive: "Mi Fitness archive", mi_fitness: "Mi Fitness sample", android: "Android sample", health_connect: "Health Connect" },
    dailySleep: "Daily total", sleepTotal: "Today · sleep and naps", todayTotal: "Today · Health Connect", todayDevice: "Today · Mi Fitness report", movementWarning: "Health Connect and phone samples may differ from the Mi Fitness report.", lastHour: "Last hour with data",
    dailySource: "Health Connect · Daily totals", liveMiFitness: "Mi Fitness · via Health Connect",
    diagnostics: "Import and diagnostics",
    sourceHelp: "Where does the data come from?",
    sourceHelpText: "Health Connect calculates daily totals using source priorities. Samples and archive data have their own series, including on days they overlap.",
    metrics: { steps: "Steps", sleep: "Sleep", heart_rate: "Heart rate", spo2: "SpO₂",
      distance: "Distance", active_calories: "Active calories", total_calories: "Total calories", stress: "Stress",
      resting_heart_rate: "Resting heart rate" },
    stages: { awake: "Awake", light: "Light", deep: "Deep", rem: "REM",
      sleeping: "Asleep", awake_in_bed: "Awake in bed", out_of_bed: "Out of bed", unknown: "Unknown stage" },
    workoutTypes: { outdoor_walking: "Outdoor walk", free_training: "Free training", walking: "Walk", running: "Run", biking: "Cycling", strength_training: "Strength training" },
  },
  de: {
    tab: "Nutzeraktivität", shortTab: "Aktivität", range: "Zeitraum", loading: "Aktivitätsdaten werden geladen…",
    error: "Aktivitätsdaten konnten nicht geladen werden.", retry: "Erneut versuchen",
    lastHeart: "Letzte Herzfrequenz aus Health Connect",
    changeRange: "Zeitraum ändern auf",
    empty: "Keine Daten für den gewählten Zeitraum und die Quelle.", latest: "Letzte gespeicherte Messung",
    synced: "Letzte Synchronisierung vom Handy", lastRead: "Letzter erfolgreicher Abruf", noSync: "Noch keine Übertragung", imported: "Letzter Import",
    stale: "Aktualisierung fehlgeschlagen. Die Daten stammen vom letzten erfolgreichen Abruf.",
    denied: "Diese Panel-Adresse hat keinen Zugriff auf die Aktivitätsdaten.",
    filterSource: "Aktivitätsquelle", sourceFilters: { live: "Aktuell", all: "Alle Quellen", archive: "Archiv" },
    details: "Daten anzeigen", time: "Zeit", source: "Quelle", value: "Wert", noValue: "Keine Messung",
    partial: "Unvollständiger Zeitraum", coverage: "Tage mit Daten", combinedSources: "Archiv und aktuelle Daten", combinedLiveSources: "Kombinierte Quellen", periodTotal: "Summe im Zeitraum", periodAverage: "Durchschnitt im Zeitraum", daySamples: "Anzahl der Messungen",
    perMonth: "Nach Monat", perDay: "Nach Tag", raw: "Messwerte", perHour: "Nach Stunde",
    sleepDay: "Schlaftag", lastSession: "Verlauf der Schlafsitzung", sleepNight: "Schlafabschnitt", workoutName: "Aktivität",
    phases: "Schlafphasen", score: "Schlafbewertung", noStages: "Keine Schlafphasendaten.", workouts: "Trainingseinheiten",
    periods: { "24h": "Letzte 24 Stunden", "7d": "7 Tage", "30d": "30 Tage", "90d": "90 Tage", all: "Gesamter Zeitraum" },
    sources: { archive: "Mi Fitness-Archiv", mi_fitness: "Mi-Fitness-Stichprobe", android: "Android-Stichprobe", health_connect: "Health Connect" },
    dailySleep: "Tagessumme", sleepTotal: "Heute · Schlaf und Nickerchen", todayTotal: "Heute · Health Connect", todayDevice: "Heute · Mi Fitness-Bericht", movementWarning: "Health Connect und Telefonmesswerte können vom Mi Fitness-Bericht abweichen.", lastHour: "Letzte Stunde mit Daten",
    dailySource: "Health Connect · Tagessummen", liveMiFitness: "Mi Fitness · über Health Connect",
    diagnostics: "Import und Diagnose",
    sourceHelp: "Woher kommen die Daten?",
    sourceHelpText: "Health Connect berechnet Tagessummen nach Quellenpriorität. Stichproben und Archivdaten haben eigene Reihen, auch wenn sie denselben Tag abdecken.",
    metrics: { steps: "Schritte", sleep: "Schlaf", heart_rate: "Herzfrequenz", spo2: "SpO₂",
      distance: "Strecke", active_calories: "Aktive Kalorien", total_calories: "Gesamtkalorien", stress: "Stress",
      resting_heart_rate: "Ruheherzfrequenz" },
    stages: { awake: "Wach", light: "Leicht", deep: "Tief", rem: "REM",
      sleeping: "Schlafend", awake_in_bed: "Wach im Bett", out_of_bed: "Außerhalb des Bettes", unknown: "Unbekannte Schlafphase" },
    workoutTypes: { outdoor_walking: "Spaziergang im Freien", free_training: "Freies Training", walking: "Spaziergang", running: "Lauf", biking: "Radfahren", strength_training: "Krafttraining" },
  },
};

export function activityCopy(language: string) {
  return messages[language as keyof typeof messages] ?? messages.en;
}

export type ActivityCopy = ReturnType<typeof activityCopy>;

export const activityTotalMetrics = new Set<ActivityMetric>(["steps", "distance", "active_calories", "total_calories"]);
export const activityMovementMetrics = new Set<ActivityMetric>(["steps", "distance"]);
export const activityPeriodTotalMetrics = new Set<ActivityMetric>([...activityTotalMetrics, "sleep"]);

export function summarizeActivity(series: ActivitySeries, period: ActivityPeriod, timezone: string) {
  if (series.source !== "archive" && (period === "24h" || (period === "all" && !activityMovementMetrics.has(series.metric)))) return null;

  const isTotal = activityTotalMetrics.has(series.metric);
  const localDay = new Intl.DateTimeFormat("en-CA", { timeZone: timezone, dateStyle: "short" });
  const intraday = new Map<string, { sum: number; count: number }>();
  let sum = 0;
  let days = 0;
  for (const point of series.points) {
    if (point.value == null) continue;
    if (point.day == null) {
      const day = localDay.format(new Date(point.at));
      const bucket = intraday.get(day) ?? { sum: 0, count: 0 };
      bucket.sum += point.value;
      bucket.count += 1;
      intraday.set(day, bucket);
      continue;
    }
    const covered = point.coverage_days ?? 1;
    days += covered;
    // Monthly points of averaged metrics are means of the days present in that month.
    sum += isTotal ? point.value : point.value * covered;
  }
  for (const bucket of intraday.values()) {
    sum += isTotal || series.metric === "sleep" ? bucket.sum : bucket.sum / bucket.count;
  }
  days += intraday.size;
  return days ? { sum, average: sum / days, days } : null;
}

export function selectActivityPeriodSeries(series: ActivitySeries[], period: ActivityPeriod, selectedMovement = false) {
  if (period === "24h") return null;
  if (selectedMovement && series.length) {
    // The backend already selected one source per event day before monthly rollup.
    return {
      series: { ...series[0], points: series.flatMap(item => item.points) },
      combined: series.length > 1,
      combinedLiveOnly: series.length > 1 && !series.some(item => item.source === "archive"),
    };
  }
  if (period === "all") return null;
  const archive = series.find(item => item.source === "archive");
  const live = series.find(item => item.source === "health_connect");
  if (!live) return archive ? { series: archive, combined: false } : null;
  if (!archive) return { series: live, combined: false };

  const livePoints = live.points.filter(point => point.day != null && point.value != null);
  const liveDays = new Set(livePoints.map(point => point.day));
  const archiveOnly = archive.points.filter(point =>
    point.day != null && point.value != null && !liveDays.has(point.day));
  if (!livePoints.length) return { series: archive, combined: false };
  if (!archiveOnly.length) return { series: live, combined: false };
  return { series: { ...live, points: [...archiveOnly, ...livePoints] }, combined: true };
}

// Heart rate is an average of readings, not an additive daily total.
export function summarizeHeartRate(series: ActivitySeries[], period: ActivityPeriod) {
  const sources: ActivitySource[] = ["health_connect", "mi_fitness", "android", "archive"];
  const heartSeries = series.filter(item => item.metric === "heart_rate");
  // Keep the monthly chart, but merge actual measured days before taking its overall mean.
  if (period === "all" && heartSeries.every(item => item.daily_values !== undefined)) {
    const daily = new Map<string, number>();
    for (const source of sources) {
      for (const item of heartSeries.filter(item => item.source === source)) {
        for (const [day, value] of Object.entries(item.daily_values ?? {})) {
          if (value != null && !daily.has(day)) daily.set(day, value);
        }
      }
    }
    const sum = [...daily.values()].reduce((total, value) => total + value, 0);
    return daily.size ? { average: sum / daily.size, coverage: daily.size } : null;
  }
  const points = new Map<string, ActivityPoint>();
  for (const source of sources) {
    for (const item of heartSeries.filter(item => item.source === source)) {
      for (const point of item.points) {
        if (point.value == null) continue;
        const key = period === "24h" ? String(Date.parse(point.at)) : point.day ?? point.at;
        const previous = points.get(key);
        // Prefer live readings for overlapping days. For monthly rollups retain
        // the source with the greater number of measured days.
        if (!previous || (period === "all" && (point.coverage_days ?? 1) > (previous.coverage_days ?? 1))) {
          points.set(key, point);
        }
      }
    }
  }

  let sum = 0;
  let coverage = 0;
  for (const point of points.values()) {
    const weight = period === "24h" ? 1 : point.coverage_days || 1;
    sum += point.value! * weight;
    coverage += weight;
  }
  return coverage ? { average: sum / coverage, coverage } : null;
}

export function activitySourceLabel(item: ActivityProvenance & { metric?: ActivityMetric; synced?: boolean }, copy: ActivityCopy) {
  if (item.source === "health_connect") {
    if (item.metric && activityTotalMetrics.has(item.metric) && !item.synced) return copy.dailySource;
    if (item.writer === "mi_fitness") return copy.liveMiFitness;
  }
  return copy.sources[item.source];
}

export function formatValue(value: number, unit: string, language: string, wholeUnits = false) {
  const number = new Intl.NumberFormat(language, { maximumFractionDigits: wholeUnits || unit === "steps" ? 0 : 1 });
  if (unit === "min" && value >= 60) {
    const minutes = Math.round(value);
    const hoursText = new Intl.NumberFormat(language, { style: "unit", unit: "hour" }).format(Math.floor(minutes / 60));
    const minutesText = new Intl.NumberFormat(language, { style: "unit", unit: "minute" }).format(minutes % 60);
    return minutes % 60 > 0 ? hoursText + " " + minutesText : hoursText;
  }
  if (unit === "m" && value >= 1000 && !wholeUnits) return number.format(value / 1000) + " km";
  const suffix = unit === "score" || unit === "steps" ? "" : unit;
  return suffix ? number.format(value) + " " + suffix : number.format(value);
}

export function stageName(stage: string, copy: ActivityCopy) {
  return copy.stages[stage as keyof ActivityCopy["stages"]] ?? copy.stages.unknown;
}

export function sleepSegments(session: SleepSession) {
  const start = Date.parse(session.start);
  const end = Date.parse(session.end);
  if (!(end > start)) return [];

  function segment(from: number, to: number, stage: string) {
    return { start: from, end: to, stage, width: (to - from) / (end - start) * 100 };
  }

  const stages = session.stages.map(stage => ({
    start: Math.max(start, Date.parse(stage.start)), end: Math.min(end, Date.parse(stage.end)), stage: stage.stage,
  })).filter(stage => stage.end > stage.start).sort((a, b) => a.start - b.start);
  const result = [];
  let cursor = start;
  for (const stage of stages) {
    if (stage.start > cursor) result.push(segment(cursor, stage.start, "unknown"));
    const from = Math.max(cursor, stage.start);
    if (stage.end <= from) continue;
    result.push(segment(from, stage.end, stage.stage));
    cursor = stage.end;
  }
  if (cursor < end) result.push(segment(cursor, end, "unknown"));
  return result;
}

export function activitySourceColors(theme: string): Record<ActivitySource, string> {
  return theme === "venom-light" ? { archive: "#475569", mi_fitness: "#0369a1", android: "#a21caf", health_connect: "#047857" }
    : { archive: "#94a3b8", mi_fitness: "#38bdf8", android: "#e879f9", health_connect: "#34d399" };
}

function sleepIntervals(session: SleepSession, counted: NonNullable<SleepSession["counted"]>) {
  const intervals: number[] = [];
  let minutes = 0;
  for (const segment of sleepSegments({ ...session, end: counted.end })) {
    if (["awake", "awake_in_bed", "out_of_bed"].includes(segment.stage)) {
      if (minutes) intervals.push(minutes);
      minutes = 0;
    } else if (["light", "deep", "rem", "sleeping"].includes(segment.stage)) {
      minutes += (segment.end - segment.start) / 60000;
    } else {
      return [counted.minutes];
    }
  }
  if (minutes) intervals.push(minutes);
  // Never infer extra sleep from incomplete stages or override the reported total.
  const sum = intervals.reduce((a, b) => a + b, 0);
  return Math.abs(sum - counted.minutes) < 0.001 ? intervals : [counted.minutes];
}

export function dailySleepBars(series: ActivitySeries[], records: SleepSession[] = [], timezone = "UTC") {
  const local = new Intl.DateTimeFormat("sv-SE", { timeZone: timezone });
  const intervals = new Map<string, number[]>();
  for (const record of [...records].sort((a, b) => Date.parse(a.start) - Date.parse(b.start))) {
    if (!record.counted) continue;
    const day = local.format(new Date(record.end));
    const parts = intervals.get(day) ?? [];
    parts.push(...sleepIntervals(record, record.counted));
    intervals.set(day, parts);
  }
  const days = new Map<string, ActivityPoint>();
  for (const source of ["health_connect", "mi_fitness", "archive"]) {
    for (const point of series.find(item => item.source === source)?.points ?? []) {
      if (point.day && days.get(point.day)?.value == null) days.set(point.day, point);
    }
  }
  const points = [...days.values()].sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  const parts = points.map(point => {
    const slices = intervals.get(point.day ?? "");
    if (slices && point.value != null &&
        Math.abs(slices.reduce((a, b) => a + b, 0) - point.value) < 0.001) return slices;
    return [...(point.sleep_minutes ?? [])].reverse();
  });
  const count = parts.reduce((max, day) => Math.max(max, day.length), 0);
  const sessions = Array.from({ length: count > 1 ? count : 0 }, (_, index) =>
    parts.map(day => day.length > 1 ? day[index] ?? null : null));
  return { points, sessions };
}
