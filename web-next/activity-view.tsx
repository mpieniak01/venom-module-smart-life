"use client";

import { Activity, Droplet, Flame, Footprints, HeartPulse, Moon, Route } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import { useTheme } from "@/lib/theme";

import { ActivityChart, SleepTimeline } from "./activity-charts";
import {
  activityCopy, activityPeriods, activitySourceColors, activitySourceFilters, activitySourceLabel, activityTotalMetrics,
  activityMetrics, defaultMetrics, formatValue, selectActivityPeriodSeries, summarizeActivity, type ActivityCopy, type ActivityData, type ActivityMetric,
  type ActivityPeriod, type ActivitySeries, type ActivitySource, type ActivitySourceFilter, type ActivityTotal, type SleepSession,
} from "./activity-data";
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

function SleepSessions({ sessions, copy, language, timezone }: {
  sessions: SleepSession[];
  copy: ActivityCopy;
  language: string;
  timezone: string;
}) {
  const [picked, setPicked] = useState("");
  const session = sessions.find(item => item.id === picked) ?? sessions[0];
  const date = new Intl.DateTimeFormat(language, { timeZone: timezone, dateStyle: "medium", timeStyle: "short" });

  const occurrences = new Map<string, number>();
  const options = sessions.map(item => {
    const duration = item.value == null ? copy.noValue : formatValue(item.value, "min", language);
    const label = date.format(new Date(item.end)) + " · " + activitySourceLabel(item, copy) + " · " + duration;
    const count = (occurrences.get(label) ?? 0) + 1;
    occurrences.set(label, count);
    return { id: item.id, label: count > 1 ? label + " (" + count + ")" : label };
  });

  return (
    <div className="space-y-3">
      {sessions.length > 1 && <label className="grid min-w-0 grid-cols-1 gap-1 text-sm text-theme-secondary">
        {copy.sleepNight}
        <select className={selectClass + " w-full min-w-0"} value={session.id} onChange={event => setPicked(event.target.value)}>
          {options.map(item => <option key={item.id} value={item.id}>
            {item.label}
          </option>)}
        </select>
      </label>}
      <SleepTimeline session={session} copy={copy} language={language} timezone={timezone} />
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

function MetricCard({ metric, series, sessions, period, timezone, copy, language, loading, todayTotal, history }: {
  metric: ActivityMetric;
  series: ActivitySeries[];
  sessions: SleepSession[];
  period: ActivityPeriod;
  timezone: string;
  copy: ActivityCopy;
  language: string;
  loading: boolean;
  todayTotal?: ActivityTotal;
  history?: React.ReactNode;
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
  const periodSelection = selectActivityPeriodSeries(series, period);
  const summarySeries = periodSelection?.series ?? leading;
  const summary = summarySeries ? summarizeActivity(summarySeries, period, timezone) : null;
  const hourly = period === "24h" && activityTotalMetrics.has(metric);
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
                {copy.todayTotal}
                {todayTotal.at && <> · <time dateTime={todayTotal.at}>{date.format(new Date(todayTotal.at))}</time></>}
              </p>
            </>
          ) : leading && summarySeries && leading.latest?.value != null ? (
            <>
              <p className="text-2xl font-semibold tabular-nums tracking-tight text-theme-primary">
                {summary
                  ? `${formatValue(summary.sum, summarySeries.unit, language, true)} / ${formatValue(summary.average, summarySeries.unit, language, true)}`
                  : formatValue(leading.latest.value, leading.unit, language)}
              </p>
              <p className="text-xs text-theme-secondary">
                {periodSelection?.combined ? copy.combinedSources : activitySourceLabel(summarySeries, copy)} · {summary ? (
                  <>{copy.periodTotal} / {copy.periodAverage} · {copy.coverage}{" "}
                    {new Intl.NumberFormat(language).format(summary.days)}
                    {summarySeries.source !== "archive" &&
                      summarySeries.points.some(point => point.value != null && point.partial) &&
                      <span> · {copy.partial}</span>}</>
                ) : (
                  <>{hourly && <span>{copy.lastHour} · </span>}
                    <time dateTime={leading.latest.at}>{date.format(new Date(leading.latest.at))}</time>
                    {leading.latest.partial && <span> · {copy.partial}</span>}</>
                )}
              </p>
            </>
          ) : !loading && <p className="text-xs text-theme-secondary">{copy.noValue}</p>}
        </div>
      </header>
      <div className="relative min-w-0" style={{ height: 184 }}>
        {loading ? <div className="h-full rounded-xl bg-theme-overlay" aria-hidden /> :
          hasChart ? <ActivityChart metric={metric} series={series} period={period} timezone={timezone} copy={copy} language={language} />
            : history ?? <p className="grid h-full place-items-center text-center text-sm text-theme-secondary">{copy.empty}</p>}
      </div>
      {!loading && hasChart && history}
      {hasChart && <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-xs text-theme-secondary">
        <span>{pointLabel}</span>
        <ul className="flex flex-wrap gap-x-3 gap-y-1" aria-label={copy.source}>
          {series.map(item => <li key={item.source} className="inline-flex items-center gap-1.5">
            <span className="block size-2 shrink-0" style={{
              backgroundColor: colors[item.source],
              borderRadius: item.source === "mi_fitness" ? "50%" : 1,
              transform: item.source === "android" ? "rotate(45deg)" : undefined,
            }} aria-hidden />
            {activitySourceLabel(item, copy)}
          </li>)}
        </ul>
      </div>}
      {metric === "sleep" && sessions.length > 0 &&
        <SleepSessions sessions={sessions} copy={copy} language={language} timezone={timezone} />}
      {hasChart && <div className="mt-auto">
        <ActivityTable series={series} period={period} timezone={timezone} copy={copy} language={language} label={label} />
      </div>}
    </section>
  );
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
    async function load() {
      if (pending || controller.signal.aborted) return;
      pending = true;
      try {
        const response = await fetch(api + "/activity/series?" + params, {
          signal: controller.signal, cache: "no-store",
        });
        if (controller.signal.aborted) return;
        if (response.status === 403 || response.status === 401) {
          setResult({ period, error: "denied" });
          return;
        }
        if (!response.ok) throw new Error("Activity request failed");
        const payload = await response.text();
        const incoming = JSON.parse(payload) as ActivityData;
        if (controller.signal.aborted) return;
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
    for (const series of data?.series ?? []) {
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
  const date = new Intl.DateTimeFormat(language, { timeZone: timezone, dateStyle: "medium", timeStyle: "short" });
  const readTime = new Intl.DateTimeFormat(language, {
    timeZone: timezone, dateStyle: "short", timeStyle: "medium",
  });
  const todayTotals = period === "24h" && source !== "archive" ? data?.today_totals : undefined;
  const visibleMetrics = activityMetrics.filter(metric =>
    todayTotals?.[metric] || seriesByMetric.has(metric) || defaultMetrics.some(defaultMetric => defaultMetric === metric &&
      (period !== "24h" || (metric !== "distance" && metric !== "active_calories"))));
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
      sessions={sessions} period={period} timezone={timezone} copy={copy} language={language} loading={!ready}
      history={metric === "heart_rate" ? heartHistory : undefined}
      todayTotal={todayTotals?.[metric]} />;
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
        {!ready && <p className="text-sm text-theme-secondary" role="status">{copy.loading}</p>}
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
      {current?.error && <div className="glass-panel space-y-3 rounded-xl p-4 text-sm text-theme-primary" role="status">
        <p>{errorMessage}</p>
        <Button type="button" variant="outline" onClick={() => setAttempt(value => value + 1)}>{copy.retry}</Button>
      </div>}
      {ready && data && !hasData && <p className="glass-panel rounded-xl p-4 text-sm text-theme-secondary" role="status">
        {copy.empty}
      </p>}
      {ready && !hasData && previous && card("heart_rate")}
      {(!ready || hasData) && <div className="grid gap-3 lg:grid-cols-2">{visibleMetrics.map(card)}</div>}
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
    </div>
  );
}
