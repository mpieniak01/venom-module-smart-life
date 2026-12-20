"use client";

import type { Chart } from "chart.js";
import { useEffect, useMemo, useRef, useState } from "react";
import { PanelPlaceholder } from "./panel-placeholder";
import { Button } from "@/components/ui/button";
import { useTheme } from "@/lib/theme";

import { api, displayMode, type DetailsCopy, type Device, type Metric } from "./devices";

export type Period = "24h" | "7d";
type Point = { at: string; state: string };
type Series = {
  kind: "state" | "mode" | "reading" | "event" | "daily_energy" | Metric;
  points: Point[];
  label?: string;
  unit?: string;
  chart?: boolean;
};
type FetchState = { key: string; series?: Series[]; endAt?: number; error?: true };
type ChartPoint = { x: number; y: number | null };

function numericValue(state: string) {
  return state.trim() && Number.isFinite(Number(state)) ? Number(state) : null;
}

function lightTimeline(points: Point[], endAt: number): ChartPoint[] {
  const values: ChartPoint[] = [];
  for (const point of points) {
    const x = Date.parse(point.at);
    const y = point.state === "on" ? 1 : point.state === "off" ? 0 : null;
    const previous = values.at(-1);
    if (previous?.y === y) continue;
    if (y === null && previous?.y != null) values.push({ x, y: previous.y });
    values.push({ x, y });
  }
  const last = values.at(-1);
  if (last?.y != null && last.x < endAt) values.push({ x: endAt, y: last.y });
  return values;
}

function HistoryChart({ points, language, label, latest, unit, daily, timeline }: {
  points: Point[]; language: string; label: string; latest?: string; unit?: string; daily?: boolean;
  timeline?: { startAt: number; endAt: number; on: string; off: string };
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const { theme } = useTheme();

  useEffect(() => {
    let chart: Chart | undefined;
    let cancelled = false;
    void import("chart.js/auto").then(({ default: Chart }) => {
      if (cancelled || !canvas.current) return;
      const themeColors = getComputedStyle(canvas.current);
      const axis = themeColors.getPropertyValue("--text-secondary").trim() || "#94a3b8";
      const grid = themeColors.getPropertyValue("--ui-border").trim() || "rgba(148, 163, 184, 0.18)";
      const palette = theme === "venom-light" ? { activity: "#6d28d9", measurement: "#0369a1" } :
        { activity: "#a78bfa", measurement: "#38bdf8" };
      const accent = timeline ? palette.activity : palette.measurement;
      const date = new Intl.DateTimeFormat(language, daily ? { day: "numeric", month: "short" } :
        { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
      const stateLabel = (value: number | null) => value === 1 ? timeline?.on ?? "" : timeline?.off ?? "";
      const data = timeline ? lightTimeline(points, timeline.endAt) :
        points.map(point => ({ x: Date.parse(point.at), y: numericValue(point.state) }));
      chart = new Chart(canvas.current, {
        type: daily ? "bar" : "line",
        data: { datasets: [{
          label: unit ? label + " (" + unit + ")" : label,
          data,
          borderColor: accent, borderWidth: daily ? 0 : 2,
          backgroundColor: daily ? accent : timeline ? "rgba(167, 139, 250, 0.14)" : "rgba(56, 189, 248, 0.16)",
          pointRadius: data.length === 1 ? 3 : 0,
          pointHoverRadius: 4, fill: !daily, stepped: timeline ? "before" : false,
        }] },
        options: {
          animation: false, parsing: false, maintainAspectRatio: false,
          interaction: { mode: "nearest", axis: "x", intersect: false },
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: {
              title: items => items.length ? date.format(items[0].parsed.x ?? 0) : "",
              label: timeline ? context => stateLabel(context.parsed.y) : undefined,
            } },
          },
          scales: {
            x: {
              type: "linear", min: timeline?.startAt, max: timeline?.endAt, offset: daily,
              grid: { display: false },
              ticks: { color: axis, maxTicksLimit: 5, maxRotation: 0, callback: value => date.format(Number(value)) },
            },
            y: {
              max: timeline ? 1 : undefined, offset: Boolean(timeline), beginAtZero: true,
              grid: { color: grid }, title: { display: Boolean(unit), text: unit, color: axis },
              ticks: { color: axis, stepSize: timeline ? 1 : undefined,
                callback: timeline ? value => stateLabel(Number(value)) : undefined },
            },
          },
        },
      });
    }).catch(() => undefined);
    return () => { cancelled = true; chart?.destroy(); };
  }, [points, language, daily, label, unit, timeline, theme]);

  return (
    <section className="glass-panel min-w-0 space-y-3 rounded-2xl p-4 sm:p-5" aria-label={label}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h2 className="text-sm font-semibold text-theme-primary">{label}</h2>
        {latest && <p className="font-semibold tabular-nums text-theme-secondary">{latest}</p>}
      </div>
      <div className="relative min-w-0" style={{ height: 224 }}>
        <canvas ref={canvas} role="img" aria-label={label} />
      </div>
    </section>
  );
}

const selectClass = "rounded-md border border-theme bg-theme-overlay-strong p-2 text-theme-primary";

export function History({ devices, deviceId, setDeviceId, period, setPeriod, revision, copy, language, states, offline }: {
  devices?: Device[]; deviceId: string; setDeviceId: (id: string) => void; period: Period;
  setPeriod: (period: Period) => void; revision: number; copy: DetailsCopy; language: string;
  states: Record<string, string>; offline: boolean;
}) {
  const selected = devices?.find(device => device.entity_id === deviceId) ?? devices?.[0];
  const target = selected?.entity_id;
  const [attempt, setAttempt] = useState(0);
  const key = `${target}/${period}/${revision}/${attempt}`;
  const [result, setResult] = useState<FetchState>();
  const series = result?.key === key ? result.series : undefined;
  const error = result?.key === key && result.error;
  const date = new Intl.DateTimeFormat(language, { dateStyle: "short", timeStyle: "short" });

  useEffect(() => {
    if (!target || offline) return;
    const controller = new AbortController();
    const params = new URLSearchParams({ device_id: target, range: period });
    const endAt = Date.now();
    void fetch(api + "/history?" + params, { signal: controller.signal, cache: "no-store" })
      .then(async response => {
        if (!response.ok) throw new Error("History request failed");
        const series: Series[] = await response.json();
        if (!controller.signal.aborted) setResult({ key, series, endAt });
      }).catch(() => {
        if (!controller.signal.aborted) setResult({ key, error: true });
      });
    return () => controller.abort();
  }, [target, period, offline, key]);

  const charts = series?.filter(item => (item.chart || item.kind === "pm25") &&
    item.points.some(point => numericValue(point.state) !== null)) ?? [];
  const lightActivity = target?.startsWith("light.") ? series?.find(item => item.kind === "state" &&
    item.points.some(point => point.state === "on" || point.state === "off")) : undefined;
  const endAt = result?.endAt;
  const timeline = useMemo(() => endAt === undefined ? undefined : {
    startAt: endAt - (period === "7d" ? 7 : 1) * 86_400_000, endAt, on: states.on, off: states.off,
  }, [endAt, period, states]);
  const rows = series?.flatMap(item =>
    item.points.map(point => ({ ...point, series: item }))
  ).sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
  const day = new Intl.DateTimeFormat(language, { dateStyle: "short" });
  const decimal = new Intl.NumberFormat(language, { maximumFractionDigits: 3 });

  function historyLabel(item: Series) {
    switch (item.kind) {
      case "state": return copy.state;
      case "mode": return selected?.vacuum_mode ? copy.cleaningMode : copy.mode;
      case "reading":
      case "event": return item.label ?? copy.measure;
      case "daily_energy": return copy.dailyEnergy;
      default: return copy.metrics[item.kind];
    }
  }

  function historyUnit(item: Series) {
    if (item.unit) return item.unit;
    if (item.kind === "state" || item.kind === "mode" || item.kind === "event" ||
        item.kind === "reading" || item.kind === "daily_energy") return undefined;
    return selected?.purifier?.measurements[item.kind]?.unit ?? (item.kind === "pm25" ? "µg/m³" : undefined);
  }

  function historyValue(item: Series, state: string) {
    if (item.kind === "event") return copy.detected;
    if (item.kind === "mode") return displayMode(state, copy);
    const unit = historyUnit(item);
    return unit && state.trim() && Number.isFinite(Number(state))
      ? decimal.format(Number(state)) + " " + unit : states[state] ?? state;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-3">
        <label className="grid gap-1">{copy.device}
          <select className={selectClass} value={target ?? ""}
            onChange={event => setDeviceId(event.target.value)}>
            <option value="" disabled>{copy.choose}</option>
            {devices?.map(device => <option key={device.entity_id} value={device.entity_id}>{device.name}</option>)}
          </select>
        </label>
        <label className="grid gap-1">{copy.range}
          <select className={selectClass} value={period}
            onChange={event => setPeriod(event.target.value === "7d" ? "7d" : "24h")}>
            <option value="24h">{copy.day}</option>
            <option value="7d">{copy.week}</option>
          </select>
        </label>
      </div>
      {offline ? <p role="status">{copy.unavailable}</p> :
        !target ? <p>{copy.choose}</p> :
        error ? <div role="status"><p>{copy.failed}</p><Button variant="outline" type="button"
          onClick={() => setAttempt(value => value + 1)}>{copy.retry}</Button></div> :
        !rows ? <PanelPlaceholder /> :
        rows.length === 0 ? <p>{copy.empty}</p> : (
          <>
            {(charts.length > 0 || lightActivity) && (
              <div className={"grid gap-3" + (charts.length + Number(Boolean(lightActivity)) > 1 ? " xl:grid-cols-2" : "")}>
                {lightActivity && timeline && <HistoryChart points={lightActivity.points} language={language}
                  label={copy.lightActivity} timeline={timeline}
                  latest={historyValue(lightActivity, lightActivity.points.at(-1)?.state ?? "")} />}
                {charts.map((item, index) => {
                  const label = item.kind === "pm25" ? copy.chart : historyLabel(item);
                  const last = item.points.at(-1);
                  return <HistoryChart key={label + index} points={item.points} language={language}
                    label={label} unit={historyUnit(item)} daily={item.kind === "daily_energy"}
                    latest={last === undefined ? undefined : historyValue(item, last.state)} />;
                })}
              </div>
            )}
            {selected?.energy_history && !series?.some(item => item.kind === "daily_energy" && item.points.length) &&
              <p className="text-sm text-theme-secondary">{copy.noDailyEnergy}</p>}
            <div role="region" aria-label={copy.history} tabIndex={0} className="max-h-[28rem] overflow-auto">
              <table className="w-full text-left text-sm">
                <thead><tr><th scope="col" className="p-2">{copy.time}</th>
                  <th scope="col" className="p-2">{copy.measure}</th>
                  <th scope="col" className="p-2">{copy.value}</th></tr></thead>
                <tbody>{rows.map((row, index) => (
                  <tr key={row.series.kind + row.at + index} className="border-t border-theme">
                    <td className="whitespace-nowrap p-2"><time dateTime={row.at}>
                      {(row.series.kind === "daily_energy" ? day : date).format(new Date(row.at))}
                    </time></td>
                    <td className="p-2">{historyLabel(row.series)}</td>
                    <td className="p-2">{historyValue(row.series, row.state)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </>
        )}
    </div>
  );
}
