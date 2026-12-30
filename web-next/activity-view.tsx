"use client";

import { Activity, Droplet, Flame, Footprints, HeartPulse, Moon, Route } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { PanelPlaceholder } from "./panel-placeholder";
import { Button } from "@/components/ui/button";
import { useTheme } from "@/lib/theme";

import { ActivityChart, SleepTimeline } from "./activity-charts";
import {
  activityCopy, activityDayAxis, dailySleepBars, activityPeriods, activitySourceColors, activitySourceFilters, activitySourceLabel, activityPeriodTotalMetrics, activityTotalMetrics, activityMovementMetrics,
  activityMetrics, defaultMetrics, formatValue, selectActivityPeriodSeries, summarizeActivity, summarizeHeartRate, type ActivityCopy, type ActivityData, type ActivityDayAxis, type PhoneSync, type ActivityMetric,
  type ActivityPeriod, type ActivitySeries, type ActivitySource, type ActivitySourceFilter, type ActivityTotal, type SleepSession,
} from "./activity-data";
import { DailyInsights } from "./activity-insights";
import { SyncDiagnostics } from "./activity-diagnostics";
import { api } from "./devices";

const cardAppearance = {
  steps: { icon: Footprints, accent: "text-sky-400", mark: "bg-sky-400/10" },
  sleep: { icon: Moon, accent: "text-violet-400", mark: "bg-violet-400/10" },
  heart_rate: { icon: HeartPulse, accent: "text-rose-400", mark: "bg-rose-400/10" },
  spo2: { icon: Droplet, accent: "text-cyan-400", mark: "bg-cyan-400/10" },
  distance: { icon: Route, accent: "text-sky-400", mark: "bg-sky-400/10" },
  active_calories: { icon: Flame, accent: "text-amber-400", mark: "bg-amber-400/10" },
  total_calories: { icon: Flame, accent: "text-orange-400", mark: "bg-orange-400/10" },
  stress: { icon: Activity, accent: "text-violet-400", mark: "bg-violet-400/10" },
  resting_heart_rate: { icon: HeartPulse, accent: "text-rose-400", mark: "bg-rose-400/10" },
};

const headlineSourceOrder = { health_connect: 0, mi_fitness: 1, archive: 2, android: 3 };
const selectClass = "min-h-11 rounded-xl border border-theme bg-theme-overlay-strong px-3 text-theme-primary";
const columnClass = "p-2 align-top";

function SleepSessions({ sessions, points, picked, onDay, copy, language, timezone }: {
  sessions: SleepSession[];
  points: ActivitySeries["points"];
  picked: string;
  onDay: (day: string) => void;
  copy: ActivityCopy;
  language: string;
  timezone: string;
}) {
  const local = new Intl.DateTimeFormat("sv-SE", { timeZone: timezone });
  const date = new Intl.DateTimeFormat(language, { timeZone: "UTC", dateStyle: "medium" });
  const days = new Map<string, { total: number; sessions: SleepSession[] }>();
  for (const point of points) {
    if (point.day && point.value != null) days.set(point.day, { total: point.value, sessions: [] });
  }
  for (const item of sessions) {
    if (item.source !== "archive" && item.counted === null) continue;
    const day = local.format(new Date(item.end));
    const entry = days.get(day) ?? { total: 0, sessions: [] };
    const session = item.counted
      ? { ...item, end: item.counted.end, value: item.counted.minutes } : item;
    entry.sessions.push(session);
    days.set(day, entry);
  }
  for (const [day, entry] of days) {
    if (entry.sessions.some(item => item.source !== "archive")) {
      entry.sessions = entry.sessions.filter(item => item.source !== "archive");
    }
    entry.sessions.sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
    if (!points.length) entry.total = entry.sessions.reduce((sum, item) => sum + (item.value ?? 0), 0);
    else if (!entry.total) days.delete(day);
  }
  const keys = [...days.keys()].sort().reverse();
  if (!keys.length) return null;
  const selected = days.has(picked) ? picked : keys[0];
  const visible = days.get(selected)!.sessions;
  return (
    <div className="space-y-3">
      <label className="grid min-w-0 grid-cols-1 gap-1 text-sm text-theme-secondary">
        {copy.sleepDay}
        <select className={selectClass + " w-full min-w-0"} value={selected} onChange={event => onDay(event.target.value)}>
          {keys.map(day => <option key={day} value={day}>
            {date.format(new Date(day))} · {formatValue(days.get(day)!.total, "min", language)}
          </option>)}
        </select>
      </label>
      {visible.map(session => <SleepTimeline key={session.id} session={session} copy={copy} language={language} timezone={timezone} />)}
      {!visible.length && <p className="text-sm text-theme-secondary">{copy.noStages}</p>}
    </div>
  );
}

function ActivityTable({ series, period, timezone, copy, language, label }: {
  series: ActivitySeries[];
  period: ActivityPeriod;
  timezone: string;
  copy: ActivityCopy;
  language: string;
  label: string;
}) {
  const [open, setOpen] = useState(false);
  const date = new Intl.DateTimeFormat(language, period === "24h"
    ? { timeZone: timezone, dateStyle: "short", timeStyle: "short" }
    : period === "all" ? { timeZone: timezone, year: "numeric", month: "short" }
      : { timeZone: timezone, dateStyle: "short" });
  const rows = open ? series.flatMap(item => item.points.map(point => ({ ...point, series: item })))
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at)) : [];
  return (
    <details className="border-t border-theme pt-2 text-sm" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary className="w-fit cursor-pointer py-2 text-theme-primary">{copy.details}</summary>
      {open && <div role="region" aria-label={label + " · " + copy.details}
        tabIndex={0} className="max-h-64 overflow-auto">
        <table className="w-full text-start text-xs text-theme-secondary sm:text-sm">
          <thead className="text-theme-primary"><tr>
            <th scope="col" className={columnClass + " text-start"}>{copy.time}</th>
            <th scope="col" className={columnClass + " text-start"}>{copy.source}</th>
            <th scope="col" className={columnClass + " text-start"}>{copy.value}</th>
          </tr></thead>
          <tbody>{rows.map((row, index) => (
            <tr key={row.series.source + row.at + index} className="border-t border-theme">
              <td className={columnClass}><time dateTime={row.at}>{date.format(new Date(row.at))}</time></td>
              <td className={columnClass}>{activitySourceLabel(row.series, copy)}</td>
              <td className={columnClass}>
                <span className="tabular-nums">
                  {row.value === null ? copy.noValue : formatValue(row.value, row.series.unit, language)}
                </span>
                {row.low != null && row.high != null && row.low < row.high && <div className="tabular-nums">
                  {formatValue(row.low, row.series.unit, language)} – {formatValue(row.high, row.series.unit, language)}
                </div>}
                {Boolean(row.coverage_days) && <div>{copy.coverage} · {row.coverage_days}</div>}
                {row.partial && <div className="text-theme-muted">{copy.partial}</div>}
              </td>
            </tr>
          ))}</tbody>
        </table>
      </div>}
    </details>
  );
}

function MetricCard({ metric, series, sessions, period, timezone, copy, language, todayTotal, history, dayAxis, selectedMovement }: {
  metric: ActivityMetric;
  series: ActivitySeries[];
  sessions: SleepSession[];
  period: ActivityPeriod;
  timezone: string;
  copy: ActivityCopy;
  language: string;
  todayTotal?: ActivityTotal;
  selectedMovement?: boolean;
  history?: React.ReactNode;
  dayAxis?: ActivityDayAxis;
}) {
  const { icon: Icon, mark, accent } = cardAppearance[metric];
  const { theme } = useTheme();
  const colors = activitySourceColors(theme);
  const label = copy.metrics[metric];
  const date = new Intl.DateTimeFormat(language, period === "24h"
    ? { timeZone: timezone, dateStyle: "short", timeStyle: "short" }
    : period === "all" ? { timeZone: timezone, year: "numeric", month: "short" }
      : { timeZone: timezone, dateStyle: "short" });
  const readings = series.flatMap(item => item.latest?.value != null
    ? [{ ...item, latest: item.latest }] : [])
    .sort((a, b) => Date.parse(b.latest.at) - Date.parse(a.latest.at) ||
      headlineSourceOrder[a.source] - headlineSourceOrder[b.source]);
  const leading = readings[0];
  const periodSelection = selectActivityPeriodSeries(series, period, selectedMovement);
  const summarySeries = periodSelection?.series ?? leading;
  const summary = metric !== "heart_rate" && summarySeries ? summarizeActivity(summarySeries, period, timezone) : null;
  const hasPeriodTotal = activityPeriodTotalMetrics.has(metric);
  const heartSummary = metric === "heart_rate" ? summarizeHeartRate(series, period) : null;
  const hourly = period === "24h" && activityTotalMetrics.has(metric);
  const [pickedDay, setPickedDay] = useState("");
  const sleepBars = useMemo(() =>
    metric === "sleep" && period !== "24h" && period !== "all"
      ? dailySleepBars(series, sessions, timezone) : null,
  [metric, period, series, sessions, timezone]);
  const pointLabel = period === "all" ? copy.perMonth : period !== "24h" ? copy.perDay :
    hourly ? copy.perHour : copy.raw;
  const hasChart = series.some(item => item.points.some(point => point.value != null));
  return (
    <section className="glass-panel flex min-w-0 flex-col gap-3 rounded-2xl p-4 sm:p-5" aria-label={label}>
      <header className="flex min-h-16 items-start gap-3">
        <div className={"grid size-10 shrink-0 place-items-center rounded-xl " + mark}>
          <Icon className={"size-5 " + accent} aria-hidden />
        </div>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-theme-primary">{label}</h2>
          {todayTotal ? (
            <>
              <p className="text-2xl font-semibold tabular-nums tracking-tight text-theme-primary">
                {formatValue(todayTotal.value, todayTotal.unit, language)}
              </p>
              <p className="text-xs text-theme-secondary">
                {metric === "sleep" ? copy.sleepTotal : todayTotal.source === "archive" ? copy.todayDevice : copy.todayTotal}
                {todayTotal.at && <> · <time dateTime={todayTotal.at}>{date.format(new Date(todayTotal.at))}</time></>}
              </p>
            </>
          ) : metric === "heart_rate" && heartSummary ? (
            <>
              <p className="text-2xl font-semibold tabular-nums tracking-tight text-theme-primary">
                {formatValue(period === "24h" ? leading?.latest.value ?? heartSummary.average : heartSummary.average, "bpm", language)}
              </p>
              <p className="text-xs text-theme-secondary">
                {period === "24h" && leading && <>{activitySourceLabel(leading, copy)} ·
                  {" "}<time dateTime={leading.latest.at}>{date.format(new Date(leading.latest.at))}</time> · </>}
                {copy.periodAverage}{period === "24h" && <>{" "}{formatValue(heartSummary.average, "bpm", language)}</>}
                {" · "}{period === "24h" ? copy.daySamples : copy.coverage}{" "}
                {new Intl.NumberFormat(language).format(heartSummary.coverage)}
              </p>
            </>
          ) : leading && summarySeries && leading.latest?.value != null ? (
            <>
              <p className="text-2xl font-semibold tabular-nums tracking-tight text-theme-primary">
                {summary
                  ? hasPeriodTotal
                    ? `${formatValue(summary.sum, summarySeries.unit, language, true)} / ${formatValue(summary.average, summarySeries.unit, language, true)}`
                    : formatValue(summary.average, summarySeries.unit, language, true)
                  : formatValue(leading.latest.value, leading.unit, language)}
              </p>
              <p className="text-xs text-theme-secondary">
                {periodSelection?.combined ? (periodSelection.combinedLiveOnly ? copy.combinedLiveSources : copy.combinedSources) : activitySourceLabel(summarySeries, copy)} · {summary ? (
                  <>{hasPeriodTotal && <>{copy.periodTotal} / </>}{copy.periodAverage} · {copy.coverage}{" "}
                    {new Intl.NumberFormat(language).format(summary.days)}
                    {(selectedMovement || summarySeries.source !== "archive") &&
                      summarySeries.points.some(point => point.value != null && point.partial) &&
                      <span> · {copy.partial}</span>}</>
                ) : (
                  <>{hourly && <span>{copy.lastHour} · </span>}
                    <time dateTime={leading.latest.at}>{date.format(new Date(leading.latest.at))}</time>
                    {leading.latest.partial && <span> · {copy.partial}</span>}</>
                )}
              </p>
            </>
          ) : <p className="text-xs text-theme-secondary">{copy.noValue}</p>}
        </div>
      </header>
      {activityMovementMetrics.has(metric) && (
        series.some(item => item.source !== "archive") ||
        (todayTotal && todayTotal.source !== "archive")
      ) && <p className="text-xs text-theme-secondary">{copy.movementWarning}</p>}
      <div className="relative min-w-0" style={{ height: 184 }}>
        {hasChart ? <ActivityChart sleepBars={sleepBars} onDay={setPickedDay} metric={metric} series={series} period={period} timezone={timezone} copy={copy} language={language} dayAxis={dayAxis} />
            : history ?? <p className="grid h-full place-items-center text-center text-sm text-theme-secondary">{copy.empty}</p>}
      </div>
      {hasChart && history}
      {hasChart && <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-xs text-theme-secondary">
        <span>{pointLabel}</span>
        <ul className="flex flex-wrap gap-x-3 gap-y-1" aria-label={copy.source}>
          {sleepBars ? <>
            <li className="inline-flex items-center gap-1.5">
              <span className="size-2 rounded-sm" style={{ backgroundColor: theme === "venom-light" ? "#6d28d9" : "#b39aff" }} />
              {copy.dailySleep}
            </li>
            {sleepBars.sessions.length > 0 && <li className="inline-flex items-center gap-1.5">
              <span className="size-2 rounded-sm" style={{ backgroundColor: theme === "venom-light" ? "#047857" : "#34d399" }} />
              {copy.sleepNight}
            </li>}
          </> : series.map(item => <li key={item.source} className="inline-flex items-center gap-1.5">
            <span className="block size-2 shrink-0" style={{
              backgroundColor: colors[item.source],
              borderRadius: item.source === "mi_fitness" ? "50%" : 1,
              transform: item.source === "android" ? "rotate(45deg)" : undefined,
            }} aria-hidden />
            {activitySourceLabel(item, copy)}
          </li>)}
        </ul>
      </div>}
      {metric === "sleep" && (sessions.length > 0 || sleepBars?.points.length) &&
        <SleepSessions picked={pickedDay} onDay={setPickedDay} points={sleepBars?.points ?? []} sessions={sessions} copy={copy} language={language} timezone={timezone} />}
      {hasChart && <div className="mt-auto">
        <ActivityTable series={series} period={period} timezone={timezone} copy={copy} language={language} label={label} />
      </div>}
    </section>
  );
}

const phoneLabels = {
  pl: ["Tętno", "Pobrano", "Nowe", "Telefon niedostępny", "Błąd pobierania", "Brak aktualnego raportu", "Konflikty"],
  en: ["Heart rate", "Fetched", "New", "Phone unavailable", "Fetch failed", "Report overdue", "Conflicts"],
  de: ["Puls", "Abgerufen", "Neu", "Telefon nicht erreichbar", "Abruffehler", "Bericht überfällig", "Konflikte"],
};

function PhoneReport({ report, language, date, readAt }: {
  report: PhoneSync;
  language: string;
  date: Intl.DateTimeFormat;
  readAt: number;
}) {
  const [title, fetched, added, offline, error, overdue, conflicts] =
    phoneLabels[language === "pl" || language === "de" ? language : "en"];
  const labels = {
    pl: ["Szczegóły importu", "Ostatni pomiar", "Błędy", "Pokrycie czasowe z Health Connect (72 h)", "Obciążenie treningowe", "Temperatura ciała", "Temperatura skóry", "Masa ciała", "Stanie"],
    en: ["Import details", "Latest sample", "Errors", "Time overlap with Health Connect (72 h)", "Training load", "Body temperature", "Skin temperature", "Weight", "Standing"],
    de: ["Importdetails", "Letzte Messung", "Fehler", "Zeitliche Überdeckung mit Health Connect (72 h)", "Trainingsbelastung", "Körpertemperatur", "Hauttemperatur", "Gewicht", "Stehen"],
  }[language === "pl" || language === "de" ? language : "en"];
  const names: Record<string, string> = {
    ...activityCopy(language).metrics, training_load_sum: labels[4], body_temperature: labels[5],
    skin_temperature: labels[6], weight: labels[7], standing_interval: labels[8],
  };
  const rows = Object.entries(report.metrics ?? {});
  const invalid = rows.reduce((sum, [, r]) => sum + r.invalid, 0);
  const at = new Date(report.time);
  const stale = readAt - at.getTime() > 35 * 60_000;
  const message = stale ? overdue : report.state === "offline" ? offline : report.state === "error" ? error
    : [fetched + " " + report.samples, added + " " + report.added,
        report.conflicts ? conflicts + " " + report.conflicts : null, invalid ? labels[2] + " " + invalid : null].filter(Boolean).join(" · ");
  const ok = !stale && report.state === "ok" && !report.conflicts && !invalid;
  return <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-theme-secondary">
    <span className="inline-flex items-center gap-2 text-theme-primary">
      <HeartPulse aria-hidden size={16} />{rows.length || report.state !== "ok" ? "Mi Fitness" : title} · {report.transport === "wifi" ? "Wi-Fi" : "USB"}
    </span>
    <span className={ok ? "text-emerald-500" : "text-amber-500"}>{message}</span>
    <time className="text-xs tabular-nums" dateTime={report.time}>{date.format(at)}</time>
    {rows.length > 0 && <details className="min-w-0 w-full">
      <summary className="w-fit cursor-pointer py-2 text-theme-primary">{labels[0]}</summary>
      <div className="overflow-x-auto">
        <table className="w-full text-right text-xs tabular-nums">
          <thead><tr>{["Mi Fitness", labels[1], fetched, added, conflicts, labels[2], labels[3]].map(label =>
            <th key={label} scope="col" className="px-2 py-2 first:text-left">{label}</th>)}</tr></thead>
          <tbody>{rows.map(([key, r]) => <tr key={key} className="border-t border-white/10">
            <th scope="row" className="px-2 py-2 text-left text-theme-primary">{names[key] ?? key}</th>
            <td className="whitespace-nowrap px-2">{r.latest ? date.format(new Date(r.latest)) : "—"}</td>
            {[r.samples, r.added, r.conflicts, r.invalid].map((n, i) =>
              <td key={i} className={i > 1 && n ? "px-2 text-amber-500" : "px-2"}>{n}</td>)}
            <td className="px-2">{r.reference ? r.overlap + "/" + r.reference : "—"}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>}
  </div>;
}

function ReaderRegistry({ data, language, date }: { data: ActivityData; language: string; date: Intl.DateTimeFormat }) {
  const [title, fetched, added, conflicts, errors, direct, comparison, backup, logs, none, idle, waiting] = {
    pl: ["Źródła i synchronizacja", "Odczytano", "Nowe", "Różnice", "Błędy", "Health Connect przez ADB · co 15 min", "Porównanie i sumy dobowe", "Eksport CSV Xiaomi · po dostarczeniu plików", "Logi Mi Fitness · uzupełnianie braków", "Brak raportu", "Bez osobnego zadania USB", "Ostatni odczyt niepełny lub nieudany"],
    en: ["Sources and sync", "Read", "New", "Differences", "Errors", "Health Connect via ADB · every 15 min", "Comparison and daily totals", "Xiaomi CSV export · on file delivery", "Mi Fitness logs · gap filling", "No report", "No separate USB job", "Last read incomplete or failed"],
    de: ["Quellen und Synchronisierung", "Gelesen", "Neu", "Abweichungen", "Fehler", "Health Connect über ADB · alle 15 Min.", "Vergleich und Tagessummen", "Xiaomi CSV · nach Dateieingang", "Mi Fitness Protokolle · Lücken schließen", "Kein Bericht", "Kein separater USB-Auftrag", "Letzter Abruf unvollständig oder fehlgeschlagen"],
  }[language === "pl" || language === "de" ? language : "en"];
  const phone = data.phone_sync;
  const items = [
    ["Venom Health Pilot", direct, data.readers?.pilot, phone?.pilot === "error" || phone?.pilot === "partial"],
    ["Mi Fitness", logs, phone && { at: phone.time, samples: phone.samples, added: phone.added, conflicts: phone.conflicts, errors: undefined }, phone && phone.state !== "ok"],
    ["Life Dashboard", comparison, data.readers?.dashboard, false],
    ["Xiaomi", backup, data.readers?.archive, phone?.inbox === "error"],
  ] as const;
  return <details className="text-sm text-theme-secondary">
    <summary className="w-fit cursor-pointer py-2 text-theme-primary">{title}</summary>
    <div className="grid gap-2 md:grid-cols-2">{items.map(([name, purpose, r, failed]) =>
      <div key={name} className="rounded-lg border border-white/10 p-3">
        <strong className="text-theme-primary">{name}</strong>
        <p>{purpose}</p>
        {failed && <p className="text-amber-500">{waiting}</p>}
        <div className="mt-1 text-xs tabular-nums">{r ? date.format(new Date(r.at)) : none}</div>
        {r && <p className="mt-1 flex flex-wrap gap-x-3 text-xs tabular-nums">
          {r.samples != null && <span>{fetched} {r.samples}</span>}
          {r.added != null && <span>{added} {r.added}</span>}
          {!!r.conflicts && <span className="text-amber-500">{conflicts} {r.conflicts}</span>}
          {!!r.errors && <span className="text-amber-500">{errors} {r.errors}</span>}
        </p>}
      </div>
    )}</div>
    <p className="py-2 text-xs">{idle}</p>
  </details>;
}

type ActivitySnapshot = { data: ActivityData; payload: string; readAt: number };
type QueryResult = {
  period: ActivityPeriod;
  snapshot?: ActivitySnapshot;
  error?: "unavailable" | "denied";
};

export function ActivityView({ language, period, setPeriod, source, setSource, revision }: {
  language: string;
  period: ActivityPeriod;
  setPeriod: (period: ActivityPeriod) => void;
  source: ActivitySourceFilter;
  setSource: (source: ActivitySourceFilter) => void;
  revision: number;
}) {
  const copy = activityCopy(language);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<QueryResult>();
  const current = result?.period === period ? result : undefined;
  const snapshot = current?.snapshot;
  const data = snapshot?.data;
  const ready = current !== undefined;

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ period });
    let pending = false;
    let etag: string | null = null;
    async function load() {
      if (pending || controller.signal.aborted) return;
      pending = true;
      try {
        const response = await fetch(api + "/activity/series?" + params, {
          signal: controller.signal, cache: "no-store",
          headers: etag ? { "If-None-Match": etag } : undefined,
        });
        if (controller.signal.aborted) return;
        if (response.status === 403 || response.status === 401) {
          etag = null;
          setResult({ period, error: "denied" });
          return;
        }
        if (response.status === 304 && etag) {
          const readAt = Date.now();
          setResult(previous => previous?.period === period && previous.snapshot
            ? { period, snapshot: { ...previous.snapshot, readAt } }
            : previous);
          return;
        }
        if (!response.ok) throw new Error("Activity request failed");
        const payload = await response.text();
        const incoming = JSON.parse(payload) as ActivityData;
        if (controller.signal.aborted) return;
        etag = response.headers.get("ETag");
        const readAt = Date.now();
        setResult(previous => {
          const cached = previous?.snapshot;
          // Keep the series stable so unchanged responses do not rebuild charts.
          const data = previous?.period === period && cached?.payload === payload
            ? cached.data : incoming;
          return { period, snapshot: { data, payload, readAt } };
        });
      } catch {
        if (!controller.signal.aborted) {
          setResult(previous => ({
            period,
            snapshot: previous?.period === period ? previous.snapshot : undefined,
            error: "unavailable",
          }));
        }
      } finally {
        pending = false;
      }
    }
    function refreshVisible() {
      if (document.visibilityState === "visible") void load();
    }
    void load();
    const timer = window.setInterval(refreshVisible, 30_000);
    document.addEventListener("visibilitychange", refreshVisible);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshVisible);
    };
  }, [period, revision, attempt]);

  const { seriesByMetric, sessions, workouts } = useMemo(() => {
    const selectedSource: ActivitySource = source === "live" ? "health_connect" : "archive";
    function matches(item: { source: ActivitySource }) {
      return source === "all" || item.source === selectedSource;
    }
    const seriesByMetric = new Map<ActivityMetric, ActivitySeries[]>();
    const selected = source === "all" && data?.movement_series;
    const displayed = selected
      ? [...data.series.filter(item => !activityMovementMetrics.has(item.metric)), ...selected]
      : data?.series ?? [];
    for (const series of displayed) {
      if (series.metric === "resting_heart_rate") continue;
      if (!matches(series) && !(source === "live" && series.synced)) continue;
      const existing = seriesByMetric.get(series.metric);
      if (existing) existing.push(series);
      else seriesByMetric.set(series.metric, [series]);
    }
    const sessions = (data?.sleep_sessions ?? []).filter(matches)
      .sort((a, b) => Date.parse(b.end) - Date.parse(a.end));
    const workouts = (data?.workouts ?? []).filter(matches);
    return { seriesByMetric, sessions, workouts };
  }, [data, source]);

  const timezone = data?.timezone ?? "UTC";
  const axisEnd = period === "24h" ? snapshot?.readAt : undefined;
  const dayAxis = useMemo(() =>
    axisEnd === undefined ? undefined : activityDayAxis(axisEnd, timezone), [axisEnd, timezone]);

  const date = new Intl.DateTimeFormat(language, { timeZone: timezone, dateStyle: "medium", timeStyle: "short" });
  const readTime = new Intl.DateTimeFormat(language, {
    timeZone: timezone, dateStyle: "short", timeStyle: "medium",
  });
  const todayTotals = period === "24h" && source !== "archive"
    ? { ...data?.today_totals, ...(source === "all" ? data?.movement_today_totals : undefined) }
    : undefined;
  const visibleMetrics = activityMetrics.filter(metric => metric !== "resting_heart_rate" && (
    todayTotals?.[metric] || seriesByMetric.has(metric) || defaultMetrics.some(defaultMetric => defaultMetric === metric &&
      (period !== "24h" || (metric !== "distance" && metric !== "active_calories")))));
  const lastMeasurement = data?.last_measurement_at;
  const lastSync = data?.last_synced_at;
  const hasData = (todayTotals && Object.keys(todayTotals).length > 0) || seriesByMetric.size > 0 || sessions.length > 0 || workouts.length > 0;
  const errorMessage = current?.error === "denied" ? copy.denied : data ? copy.stale : copy.error;

  const previous = source !== "archive" && data?.previous_heart_rate;
  const heartHistory = previous ? (
    <div className="flex h-full flex-col items-center justify-center gap-3 text-center text-sm text-theme-secondary">
      <p>{copy.lastHeart} · <time dateTime={previous.at}>{date.format(new Date(previous.at))}</time></p>
      <Button type="button" variant="outline" onClick={() => setPeriod(previous.period)}>
        {copy.changeRange} {copy.periods[previous.period]}
      </Button>
    </div>
  ) : undefined;

  function card(metric: ActivityMetric) {
    return <MetricCard key={metric} metric={metric} series={seriesByMetric.get(metric) ?? []}
      sessions={sessions} period={period} timezone={timezone} copy={copy} language={language}
      history={metric === "heart_rate" ? heartHistory : undefined}
      todayTotal={todayTotals?.[metric]} selectedMovement={source === "all" && Boolean(data?.movement_series) && activityMovementMetrics.has(metric)} dayAxis={dayAxis} />;
  }

  return (
    <div className="space-y-4" aria-busy={!ready}>
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="grid w-full min-w-0 grid-cols-2 gap-2 sm:w-auto sm:gap-3">
          <label className="grid min-w-0 gap-1 text-sm text-theme-secondary">
            {copy.range}
            <select className={selectClass + " min-w-0 w-full"} value={period}
              onChange={event => setPeriod(event.target.value as ActivityPeriod)}>
              {activityPeriods.map(value => <option key={value} value={value}>{copy.periods[value]}</option>)}
            </select>
            {dayAxis && <span className="text-xs tabular-nums">
              {date.format(dayAxis.start)} – {date.format(dayAxis.end)}
            </span>}
          </label>
          <label className="grid min-w-0 gap-1 text-sm text-theme-secondary">
            {copy.filterSource}
            <select className={selectClass + " min-w-0 w-full"} value={source}
              onChange={event => setSource(event.target.value as ActivitySourceFilter)}>
              {activitySourceFilters.map(value =>
                <option key={value} value={value}>{copy.sourceFilters[value]}</option>)}
            </select>
          </label>
        </div>
        {snapshot && <dl className="space-y-1 text-xs text-theme-secondary">
          <div className="flex flex-wrap gap-x-2">
            <dt>{copy.latest}</dt>
            <dd>{lastMeasurement
              ? <time dateTime={lastMeasurement}>{date.format(new Date(lastMeasurement))}</time>
              : copy.noValue}</dd>
          </div>
          <div className="flex flex-wrap gap-x-2">
            <dt>{copy.synced}</dt>
            <dd>{lastSync ? <time dateTime={lastSync}>{date.format(new Date(lastSync))}</time> : copy.noSync}</dd>
          </div>
          <div className="flex flex-wrap gap-x-2">
            <dt>{copy.lastRead}</dt>
            <dd><time dateTime={new Date(snapshot.readAt).toISOString()}>
              {readTime.format(snapshot.readAt)}
            </time></dd>
          </div>
        </dl>}
      </header>
      {data?.insights && source !== "archive" && <DailyInsights data={data.insights} language={language} timezone={timezone} />}
      {current?.error && <div className="glass-panel space-y-3 rounded-xl p-4 text-sm text-theme-primary" role="status">
        <p>{errorMessage}</p>
        <Button type="button" variant="outline" onClick={() => setAttempt(value => value + 1)}>{copy.retry}</Button>
      </div>}
      {ready && data && !hasData && <p className="glass-panel rounded-xl p-4 text-sm text-theme-secondary" role="status">
        {copy.empty}
      </p>}
      {ready && !hasData && previous && card("heart_rate")}
      {!ready ? <PanelPlaceholder /> : hasData && <div data-smart-life-body className="grid gap-3 lg:grid-cols-2">{visibleMetrics.map(card)}</div>}
      {workouts.length > 0 && <section className="glass-panel rounded-2xl p-4 sm:p-5" aria-label={copy.workouts}>
        <h2 className="font-semibold text-theme-primary">{copy.workouts}</h2>
        <ul className="mt-2 max-h-64 divide-y divide-[var(--ui-border)] overflow-y-auto text-sm text-theme-secondary">
          {workouts.map((workout, index) => {
            const label = copy.workoutTypes[workout.label as keyof ActivityCopy["workoutTypes"]]
              ?? (/^[a-z_]+$/.test(workout.label) && workout.label !== "other" ? workout.label.replaceAll("_", " ") : copy.workoutName);
            const stats = [
              workout.minutes == null ? null : formatValue(workout.minutes, "min", language),
              workout.meters == null ? null : formatValue(workout.meters, "m", language),
              workout.kcal == null ? null : formatValue(workout.kcal, "kcal", language),
            ].filter(value => value !== null);
            return <li key={workout.source + workout.start + index}
              className="flex flex-wrap justify-between gap-x-3 gap-y-1 py-2">
              <div>
                <span className="font-medium text-theme-primary">{workout.title || label}</span>
                <p className="text-xs">{activitySourceLabel(workout, copy)}</p>
              </div>
              <div className="sm:text-end">
                {stats.length > 0 && <p className="tabular-nums">{stats.join(" · ")}</p>}
                <time dateTime={workout.start} className="text-xs">{date.format(new Date(workout.start))}</time>
              </div>
            </li>;
          })}
        </ul>
      </section>}
      <section className="glass-panel min-w-0 rounded-2xl p-4 sm:p-5" aria-label={copy.diagnostics}>
        <h2 className="font-semibold text-theme-primary">{copy.diagnostics}</h2>
        <div className="mt-2 divide-y divide-[var(--ui-border)] [&>*]:py-2 [&>*:last-child]:pb-0">
          {data?.readers && <ReaderRegistry data={data} language={language} date={date} />}
          {data?.phone_sync && snapshot && <PhoneReport report={data.phone_sync} language={language}
            date={date} readAt={snapshot.readAt} />}
          <details className="text-sm text-theme-secondary">
            <summary className="w-fit cursor-pointer py-1 text-theme-primary">{copy.sourceHelp}</summary>
            <p className="pt-1">{copy.sourceHelpText}</p>
            {data?.last_imported_at && <p className="pt-1">
              {copy.imported} · <time dateTime={data.last_imported_at}>
                {date.format(new Date(data.last_imported_at))}
              </time>
            </p>}
          </details>
          {data && <SyncDiagnostics reports={data.sync_reports ?? []} language={language} timezone={timezone} />}
        </div>
      </section>
    </div>
  );
}
