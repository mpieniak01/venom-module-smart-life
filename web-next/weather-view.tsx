"use client";

import type { Chart } from "chart.js";
import { ChevronDown, Cloud, Moon, Wind } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { PanelPlaceholder } from "./panel-placeholder";
import { Button } from "@/components/ui/button";
import { useTheme } from "@/lib/theme";

import { AstronomyBoard } from "./astronomy-board";
import { api } from "./devices";
import {
  formatWeatherValue, localWeatherDay, weatherCopy, weatherDate, weatherFields, weatherKinds,
  weatherMetricName, weatherMetricRows, weatherPeriods, weatherSourceName, type WeatherCopy,
  type WeatherPeriod, type WeatherResponse, type WeatherSample,
} from "./weather-data";
import { weatherAtNight, weatherSymbol } from "./weather-icons";

const hour = 3_600_000;
const timezoneDefault = "Europe/Warsaw";
const weatherApi = api + "/weather";
const selectClass = "min-h-11 w-full min-w-0 rounded-xl border border-theme bg-theme-overlay-strong px-3 text-theme-primary";
const columnClass = "p-2 text-start align-top";
const summaryFields: Record<WeatherSample["kind"], readonly string[]> = {
  weather: ["temperature_2m", "apparent_temperature", "relative_humidity_2m",
    "pressure_msl", "precipitation", "wind_speed_10m"],
  air: ["pm2_5", "pm10", "european_aqi", "nitrogen_dioxide", "ozone"],
  astronomy: [],
};
const detailLabels = {
  pl: ["Pozostałe odczyty", "Zwiń odczyty"],
  en: ["More readings", "Show fewer readings"],
  de: ["Weitere Messwerte", "Weniger Messwerte"],
};
const currentCards = {
  weather: { icon: Cloud, accent: "text-sky-400", mark: "bg-sky-400/10" },
  air: { icon: Wind, accent: "text-emerald-400", mark: "bg-emerald-400/10" },
  astronomy: { icon: Moon, accent: "text-violet-400", mark: "bg-violet-400/10" },
};

type ReadError = "denied" | "unavailable";
type WeatherResult = {
  key: string; data?: WeatherResponse; lastData?: WeatherResponse; payload?: string; error?: ReadError;
};

function useWeatherData(period: WeatherPeriod, day: string, revision: number) {
  const params = new URLSearchParams({ period });
  if (day) params.set("day", day);
  const key = params.toString();
  const [readRevision, markRead] = useState(0);
  const [result, setResult] = useState<WeatherResult>();
  const [refreshError, setRefreshError] = useState<ReadError>();
  const lastTrigger = useRef(Number.NEGATIVE_INFINITY);
  const lastRevision = useRef(revision);

  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    async function refresh(force = false) {
      if (pending || document.visibilityState === "hidden" ||
        (!force && Date.now() - lastTrigger.current < hour)) return;
      pending = true;
      try {
        const response = await fetch(weatherApi + "/refresh", {
          method: "POST", cache: "no-store", signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setRefreshError(!response.ok ? response.status === 401 || response.status === 403
          ? "denied" : "unavailable" : undefined);
      } catch {
        if (!controller.signal.aborted) setRefreshError("unavailable");
      } finally {
        pending = false;
        if (!controller.signal.aborted) {
          lastTrigger.current = Date.now();
          markRead(value => value + 1);
        }
      }
    }

    const manual = lastRevision.current !== revision;
    lastRevision.current = revision;
    void refresh(manual);
    const refreshVisible = () => { void refresh(); };
    const timer = window.setInterval(refreshVisible, hour);
    document.addEventListener("visibilitychange", refreshVisible);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshVisible);
    };
  }, [revision]);

  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    let timer: number | undefined;
    let attempts = 0;

    async function load() {
      if (pending || controller.signal.aborted) return;
      pending = true;
      window.clearTimeout(timer);
      try {
        const response = await fetch(weatherApi + "/series?" + key, {
          cache: "no-store", signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        if (response.status === 401 || response.status === 403) {
          setResult({ key, error: "denied" });
          return;
        }
        if (!response.ok) throw new Error("Weather request failed");
        const payload = await response.text();
        const data = JSON.parse(payload) as WeatherResponse;
        if (controller.signal.aborted) return;
        setResult(previous => previous?.key === key && previous.payload === payload && !previous.error
          ? previous : { key, payload, data });
        if (data.status === "refreshing" && attempts < 30 && document.visibilityState !== "hidden") {
          attempts += 1;
          timer = window.setTimeout(() => { void load(); }, 2_000);
        }
      } catch {
        if (!controller.signal.aborted) setResult(previous => ({
          key, data: previous?.key === key ? previous.data : undefined,
          lastData: previous?.data ?? previous?.lastData, error: "unavailable",
        }));
      } finally {
        pending = false;
      }
    }

    function readVisible() {
      if (document.visibilityState === "visible") void load();
    }
    void load();
    document.addEventListener("visibilitychange", readVisible);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", readVisible);
    };
  }, [key, readRevision]);

  const selected = result?.key === key ? result : undefined;
  const denied = result?.error === "denied" || refreshError === "denied";
  return {
    loading: !selected && !denied,
    data: denied ? undefined : selected?.data,
    latest: denied ? undefined : result?.data ?? result?.lastData,
    error: denied ? "denied" as const : selected?.error ?? refreshError,
  };
}

function CurrentWeather({ row, language, timezone, copy, astronomy }: {
  row: WeatherSample; language: string; timezone: string; copy: WeatherCopy; astronomy?: WeatherSample;
}) {
  const { icon, mark, accent } = currentCards[row.kind];
  const symbol = row.kind === "weather"
    ? weatherSymbol(row.values.weather_code, weatherAtNight(row.time, astronomy, timezone), language)
    : undefined;
  const Icon = symbol?.icon ?? icon;
  const [expanded, setExpanded] = useState(false);
  const fields = weatherFields([row]);
  const keyFields = summaryFields[row.kind];
  const hasDetails = keyFields.length > 0 && fields.some(field => !keyFields.includes(field));
  const labels = detailLabels[language as keyof typeof detailLabels] ?? detailLabels.en;
  return <section className="glass-panel min-w-0 space-y-3 rounded-2xl p-4 sm:p-5" aria-label={copy[row.kind]}>
    <header className="flex items-start gap-3">
      <div className={"grid size-10 shrink-0 place-items-center rounded-xl " + mark}>
        <Icon className={"size-6 drop-shadow-[0_0_6px_currentColor] " + (symbol?.tone ?? accent)} aria-hidden />
      </div>
      <div className="min-w-0">
        <h3 className="text-sm font-semibold text-theme-primary">{copy[row.kind]}</h3>
        {symbol?.label && <p className="text-sm font-medium text-theme-primary">{symbol.label}</p>}
        <p className="text-xs text-theme-secondary">
          {weatherSourceName(row.source)} · <time dateTime={row.time}>{weatherDate(row.time, language, timezone)}</time>
        </p>
      </div>
    </header>
    <dl className="outdoor-metrics grid grid-cols-2 gap-x-3 gap-y-3 sm:grid-cols-3">
      {fields.map(field => <div key={field} className="min-w-0"
        data-extra-reading={hasDetails && !keyFields.includes(field) && !expanded ? "" : undefined}>
        <dt className="text-xs text-theme-secondary">{weatherMetricName(field, language)}</dt>
        <dd className="break-words text-sm font-semibold tabular-nums text-theme-primary">
          {formatWeatherValue(row.values[field], row.units[field] ?? "", field, language, timezone)}
        </dd>
      </div>)}
    </dl>
    {hasDetails && <Button type="button" className="outdoor-readings-toggle hidden min-h-9" size="sm"
      variant="ghost" aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>
      {labels[expanded ? 1 : 0]}<ChevronDown className={expanded ? "rotate-180" : ""} aria-hidden />
    </Button>}
  </section>;
}

type ChartPoint = { x: number; y: number | null };
const colors = [
  ["#0369a1", "#38bdf8"], ["#6d28d9", "#a78bfa"], ["#047857", "#34d399"],
];

function WeatherChart({ rows, field, label, daily, language, timezone }: {
  rows: WeatherSample[]; field: string; label: string; daily: boolean; language: string; timezone: string;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const { theme } = useTheme();
  useEffect(() => {
    let chart: Chart<"line", ChartPoint[]> | undefined;
    let cancelled = false;
    void import("chart.js/auto").then(({ default: Chart }) => {
      if (cancelled || !canvas.current) return;
      const style = getComputedStyle(canvas.current);
      const axis = style.getPropertyValue("--text-secondary").trim() || "#94a3b8";
      const grid = style.getPropertyValue("--ui-border").trim() || "rgba(148, 163, 184, 0.18)";
      const date = new Intl.DateTimeFormat(language, daily
        ? { timeZone: timezone, day: "numeric", month: "short" }
        : { timeZone: timezone, hour: "2-digit", minute: "2-digit" });
      const groups = new Map<string, { points: ChartPoint[]; label: string; unit: string }>();
      for (const row of rows.slice().reverse()) {
        const x = Date.parse(row.time);
        if (!Number.isFinite(x)) continue;
        const unit = row.units[field] ?? "";
        const key = row.source + "/" + unit;
        const group = groups.get(key) ?? { points: [], label: weatherSourceName(row.source), unit };
        groups.set(key, group);
        const previous = group.points.at(-1);
        if (previous && x - previous.x > (daily ? 36 : 1.5) * hour) {
          group.points.push({ x: (previous.x + x) / 2, y: null });
        }
        const value = row.values[field];
        group.points.push({ x, y: typeof value === "number" && Number.isFinite(value) ? value : null });
      }
      const series = [...groups.values()];
      const datasets = series.map(({ points, label: source }, index) => {
        const color = colors[index % colors.length][theme === "venom-light" ? 0 : 1];
        return { label: source, data: points, borderColor: color, backgroundColor: color,
          pointRadius: points.length <= 1 ? 3 : 1, borderWidth: 2, spanGaps: false };
      });
      const units = [...new Set(series.map(item => item.unit))].filter(Boolean).join(" / ");
      chart = new Chart(canvas.current, {
        type: "line", data: { datasets },
        options: {
          animation: false, parsing: false, maintainAspectRatio: false,
          interaction: { mode: "nearest", axis: "x", intersect: false },
          plugins: {
            legend: { display: datasets.length > 1, labels: { color: axis } },
            tooltip: { callbacks: {
              title: items => {
                const x = items[0]?.parsed.x;
                if (typeof x !== "number") return "";
                const iso = new Date(x).toISOString();
                return weatherDate(daily ? iso.slice(0, 10) : iso, language, timezone);
              },
              label: value => (value.dataset.label ?? "") + " · " +
                formatWeatherValue(value.parsed.y, series[value.datasetIndex].unit, field, language, timezone),
            } },
          },
          scales: {
            x: {
              type: "linear", grid: { display: false },
              ticks: { color: axis, maxTicksLimit: 5, maxRotation: 0, callback: value => date.format(Number(value)) },
            },
            y: {
              grid: { color: grid }, title: { display: Boolean(units), text: units, color: axis },
              ticks: { color: axis, maxTicksLimit: 5 },
            },
          },
        },
      });
    }).catch(() => undefined);
    return () => { cancelled = true; chart?.destroy(); };
  }, [rows, field, daily, language, timezone, theme]);
  return <div className="relative h-48 min-w-0">
    <canvas ref={canvas} role="img" aria-label={label} />
  </div>;
}

function WeatherTable({ rows, field, copy, language, timezone, initiallyOpen }: {
  rows: WeatherSample[]; field: string; copy: WeatherCopy; language: string; timezone: string;
  initiallyOpen: boolean;
}) {
  const [open, setOpen] = useState(initiallyOpen);
  const [limit, setLimit] = useState(48);
  return <details className="border-t border-theme pt-2 text-sm" open={open}
    onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="w-fit cursor-pointer py-2 text-theme-primary">{copy.details}</summary>
    {open && <>
      <div role="region" aria-label={copy.details} tabIndex={0} className="max-h-80 overflow-auto">
        <table className="w-full text-start text-xs text-theme-secondary sm:text-sm">
          <thead className="text-theme-primary"><tr>
            <th scope="col" className={columnClass}>{copy.time}</th>
            <th scope="col" className={columnClass}>{copy.source}</th>
            <th scope="col" className={columnClass}>{copy.value}</th>
          </tr></thead>
          <tbody>{rows.slice(0, limit).map(row => <tr key={row.source + "/" + row.time} className="border-t border-theme">
            <td className={columnClass}><time dateTime={row.time}>{weatherDate(row.time, language, timezone, true)}</time></td>
            <td className={columnClass}>{weatherSourceName(row.source)}</td>
            <td className={columnClass + " tabular-nums"}>
              {formatWeatherValue(row.values[field], row.units[field] ?? "", field, language, timezone)}
            </td>
          </tr>)}</tbody>
        </table>
      </div>
      {rows.length > limit && <Button type="button" variant="outline" className="mt-2"
        onClick={() => setLimit(value => value + 48)}>{copy.more}</Button>}
    </>}
  </details>;
}

export function WeatherView({ language, period, day, setPeriod, setDay, revision }: {
  language: string; period: WeatherPeriod; day: string; setPeriod: (period: WeatherPeriod) => void;
  setDay: (day: string) => void; revision: number;
}) {
  const copy = weatherCopy(language);
  const { data, latest, loading, error } = useWeatherData(period, day, revision);
  const timezone = latest?.location.timezone ?? timezoneDefault;
  const [selectedField, setSelectedField] = useState("temperature_2m");
  const [openedAt] = useState(Date.now);
  const groups = useMemo(() => {
    const rows = data?.samples ?? [];
    return weatherKinds.map(kind => ({ kind, fields: weatherFields(rows.filter(row => row.kind === kind)) }));
  }, [data?.samples]);
  const fields = groups.flatMap(group => group.fields);
  const field = fields.includes(selectedField) ? selectedField : fields[0];
  const rows = useMemo(() => field ? weatherMetricRows(data?.samples ?? [], field) : [], [data?.samples, field]);
  const label = field ? weatherMetricName(field, language) : "";
  const available = new Set(rows.filter(row => row.values[field] !== null).map(row => row.time)).size;
  const daily = data?.granularity === "day" || rows[0]?.kind === "astronomy";
  const hasChart = field !== "moon_phase" && field !== "weather_code" && rows.some(row => typeof row.values[field] === "number");
  const status = latest?.status;
  const updated = latest?.updated_at;
  const lastRead = updated ? Date.parse(updated) : openedAt;
  const today = localWeatherDay(Math.max(openedAt, lastRead), timezone);
  const current = latest?.latest ?? [];
  const astronomy = current.find(row => row.kind === "astronomy");
  const currentWeather = current.filter(row => row.kind !== "astronomy");
  const issue = error === "denied" ? copy.denied : error || status === "error" ?
    current.length ? copy.stale : copy.unavailable : status === "partial" ? copy.partial : undefined;
  const location = latest?.location.name ?? "Bemowo";

  const initial = loading && !latest;
  return <>
    {initial && <PanelPlaceholder />}
    <div hidden={initial} data-smart-life-body className="space-y-5" aria-busy={loading} style={{ container: "smart-weather / inline-size" }}>
    <style>{`
      @container smart-weather (min-width: 48rem) {
        .outdoor-overview { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); gap: 1rem; align-items: start; }
        .outdoor-overview > * { margin-block: 0; }
        .outdoor-summary { grid-template-columns: minmax(0, 1fr); align-content: start; }
        .outdoor-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); row-gap: 1rem; }
        .outdoor-metrics dd { font-size: 1rem; line-height: 1.4; }
        .outdoor-metrics [data-extra-reading] { display: none; }
        .outdoor-readings-toggle { display: inline-flex; }
        .outdoor-astronomy { grid-column: 2; grid-row: 1; }
        .astro-timeline { position: relative; }
        .astro-scrubber { position: absolute; inset: auto 0 0; height: 1.5rem; margin: 0; }
        .astro-scrubber input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: ew-resize; }
        .astro-scrubber:focus-within { outline: 2px solid currentColor; outline-offset: 3px; border-radius: .5rem; }
        .astro-scrubber output { position: absolute; bottom: calc(100% + .125rem); left: 50%; transform: translateX(-50%); pointer-events: none; }
        .astro-pin { width: .45rem; border-radius: .25rem; transform: translateX(-50%); box-shadow: 0 0 10px rgba(255,255,255,.45); }
      }
      @container smart-weather (min-width: 55rem) {
        .outdoor-metrics { grid-template-columns: repeat(3, minmax(0, 1fr)); }
      }
      @container smart-weather (min-width: 62rem) {
        .astro-readouts { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 1.25rem; align-items: start; }
        .astro-readouts > * { margin-block: 0; }
        .astro-crossings { font-size: .75rem; }
        .astro-crossings tr > :nth-child(n+2) { width: 1%; padding-inline-start: .625rem; white-space: nowrap; }
        .astro-body { display: grid; grid-template-columns: minmax(0, 1fr); justify-items: center; gap: .75rem; }
        .astro-body dl { width: 100%; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .625rem; }
      }
    `}</style>
    <header className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="text-lg font-semibold text-theme-primary">{copy.current} · {location}</h2>
        <p className="text-xs text-theme-secondary">{copy.modeled} · Open-Meteo</p>
        {error !== "denied" && <a href="#smart-life-astronomy"
          className="mt-1 inline-flex min-h-8 items-center gap-1 text-sm text-theme-primary underline decoration-teal-500 underline-offset-4">
          <Moon className="size-4 text-violet-300" aria-hidden />{copy.astronomy}
        </a>}
      </div>
      {updated && <p className="text-xs text-theme-secondary">
        {copy.updated} · <time dateTime={updated}>{weatherDate(updated, language, timezone)}</time>
      </p>}
    </header>
    {status === "refreshing" && <p className="text-sm text-theme-secondary" role="status">{copy.refreshing}</p>}
    {issue && <p className="glass-panel rounded-xl p-4 text-sm text-theme-primary" role="status">{issue}</p>}
    <div className="outdoor-overview space-y-5">
      {currentWeather.length > 0 && <div className="outdoor-summary grid gap-3 lg:grid-cols-2">
        {currentWeather.map(row => <CurrentWeather key={row.kind + "/" + row.source} row={row}
          copy={copy} language={language} timezone={timezone} astronomy={astronomy} />)}
      </div>}
      {error !== "denied" && <div className="outdoor-astronomy min-w-0 space-y-3">
        <AstronomyBoard language={language} revision={revision}
          fallback={astronomy && <CurrentWeather row={astronomy} copy={copy} language={language} timezone={timezone} />} />
      </div>}
    </div>
    {!current.length && !loading && !issue && status !== "refreshing" &&
      <p className="glass-panel rounded-xl p-4 text-sm text-theme-secondary">{copy.noValue}</p>}
    {error !== "denied" && <section className="space-y-3" aria-label={copy.history}>
      <h2 className="text-lg font-semibold text-theme-primary">{copy.history}</h2>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-3">
        <label className="grid min-w-0 gap-1 text-sm text-theme-secondary">
          {copy.range}
          <select className={selectClass} value={period}
            onChange={event => { setDay(""); setPeriod(event.target.value as WeatherPeriod); }}>
            {weatherPeriods.map(item => <option key={item} value={item}>{copy.periods[item]}</option>)}
          </select>
        </label>
        <label className="grid min-w-0 gap-1 text-sm text-theme-secondary">
          {copy.day}
          <input type="date" className={selectClass}
            value={day} max={today}
            onInput={event => setDay(event.currentTarget.value)}
            onChange={event => setDay(event.currentTarget.value)} />
        </label>
        <label className="col-span-2 grid min-w-0 gap-1 text-sm text-theme-secondary sm:col-span-1">
          {copy.metric}
          <select className={selectClass} value={field ?? ""} disabled={!field}
            onChange={event => setSelectedField(event.target.value)}>
            {!field && <option value="">{copy.noValue}</option>}
            {groups.filter(group => group.fields.length).map(group => <optgroup key={group.kind} label={copy[group.kind]}>
              {group.fields.map(item => <option key={item} value={item}>{weatherMetricName(item, language)}</option>)}
            </optgroup>)}
          </select>
        </label>
      </div>
      {loading && <p className="text-sm text-theme-secondary" role="status">{copy.loading}</p>}
      {!loading && !rows.length && <p className="glass-panel rounded-xl p-4 text-sm text-theme-secondary" role="status">
        {copy.empty}
      </p>}
      {rows.length > 0 && <div className="glass-panel min-w-0 space-y-3 rounded-2xl p-4 sm:p-5">
        <header className="flex flex-wrap items-start justify-between gap-1">
          <h3 className="text-sm font-semibold text-theme-primary">{label}</h3>
          <p className="text-xs text-theme-secondary">
            {daily ? copy.daily : copy.hourly} · {daily ? copy.daysWithData : copy.hoursWithData}{" "}
            {new Intl.NumberFormat(language).format(available)}
          </p>
        </header>
        {hasChart && <WeatherChart rows={rows} field={field} label={label} daily={daily} language={language} timezone={timezone} />}
        <WeatherTable key={period + "/" + day + "/" + field} rows={rows} field={field}
          copy={copy} language={language} timezone={timezone} initiallyOpen={!hasChart} />
      </div>}
    </section>}
  </div></>;
}
