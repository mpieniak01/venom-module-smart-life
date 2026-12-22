"use client";

import type { ChartConfiguration, Plugin } from "chart.js";
import { useEffect, useRef } from "react";

import { useTheme } from "@/lib/theme";

import { activitySourceColors, activitySourceLabel, activityTotalMetrics, dailySleepBars, formatValue, sleepSegments, stageName,
  type ActivityCopy, type ActivityDayAxis, type ActivityMetric, type ActivityPeriod, type ActivitySeries,
  type SleepSession } from "./activity-data";

const hour = 3_600_000;

type ChartPoint = {
  x: number;
  timestamp?: number;
  y: number | null;
  low?: number | null;
  high?: number | null;
  count?: number;
  coverage?: number;
  partial?: boolean;
};

const stageStyles: Record<string, string> = {
  awake: "bg-amber-400",
  rem: "bg-cyan-400",
  light: "bg-indigo-400",
  deep: "bg-violet-600",
  sleeping: "bg-sky-600",
  awake_in_bed: "bg-amber-500",
  out_of_bed: "bg-slate-400",
  unknown: "bg-theme-overlay-strong",
};

function graphPoints(series: ActivitySeries, period: ActivityPeriod, bar: boolean, dayAxis?: ActivityDayAxis) {
  const values: ChartPoint[] = [];
  const gap = (period === "24h" ? 2 : period === "all" ? 50 * 24 : 36) * hour;
  const hourly = dayAxis && activityTotalMetrics.has(series.metric);
  for (const point of series.points) {
    const x = Date.parse(point.at);
    if (!Number.isFinite(x)) continue;
    if (hourly && (x + hour <= dayAxis.start || x > dayAxis.end)) continue;
    const previous = values.at(-1);
    if (!bar && previous && x - previous.x > gap) values.push({ x: (previous.x + x) / 2, y: null });
    // Hourly totals describe the visible part of an hour, including the
    // partial first and last bins of the rolling report.
    const position = hourly ? (Math.max(x, dayAxis.start) + Math.min(x + hour, dayAxis.end)) / 2 : x;
    values.push({ x: position, timestamp: x, y: point.value, low: point.low, high: point.high,
      count: point.count, coverage: point.coverage_days, partial: point.partial });
  }
  return values;
}

function measurementRange(datasets: { data: ChartPoint[]; borderColor: string }[]): Plugin {
  return {
    id: "activityMeasurementRange",
    beforeDatasetsDraw(chart) {
      const { ctx, scales, chartArea } = chart;
      if (!chartArea) return;
      ctx.save();
      ctx.beginPath();
      ctx.rect(chartArea.left, chartArea.top, chartArea.width, chartArea.height);
      ctx.clip();
      ctx.lineWidth = 2;
      ctx.globalAlpha = 0.26;
      datasets.forEach((dataset, index) => {
        if (!chart.isDatasetVisible(index)) return;
        ctx.strokeStyle = dataset.borderColor;
        ctx.beginPath();
        for (const point of dataset.data) {
          if (point.low == null || point.high == null || point.low >= point.high) continue;
          const x = scales.x.getPixelForValue(point.x);
          ctx.moveTo(x, scales.y.getPixelForValue(point.low));
          ctx.lineTo(x, scales.y.getPixelForValue(point.high));
        }
        ctx.stroke();
      });
      ctx.restore();
    },
  };
}

export function ActivityChart({ sleepBars, onDay, metric, series, period, timezone, copy, language, dayAxis }: {
  sleepBars?: ReturnType<typeof dailySleepBars> | null;
  onDay?: (day: string) => void;
  metric: ActivityMetric;
  series: ActivitySeries[];
  period: ActivityPeriod;
  dayAxis?: ActivityDayAxis;
  timezone: string;
  copy: ActivityCopy;
  language: string;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const { theme } = useTheme();
  const bar = metric === "steps" || metric === "sleep" || metric === "distance" ||
    metric === "active_calories" || metric === "total_calories";
  const unit = series[0]?.unit;
  useEffect(() => {
    let destroyChart: (() => void) | undefined;
    let cancelled = false;
    const element = canvas.current;
    if (!element) return;
    void import("chart.js/auto").then(({ default: Chart }) => {
      if (cancelled) return;
      const vars = getComputedStyle(element);
      const axis = vars.getPropertyValue("--text-secondary").trim() || "#94a3b8";
      const grid = vars.getPropertyValue("--ui-border").trim() || "rgba(148, 163, 184, 0.2)";
      const colors = activitySourceColors(theme);
      const date = new Intl.DateTimeFormat(language, period === "24h"
        ? { timeZone: timezone, dateStyle: "short", timeStyle: "short", hourCycle: "h23" }
        : period === "all"
          ? { timeZone: timezone, month: "short", year: "numeric" }
          : { timeZone: timezone, day: "numeric", month: "short" });
      const clock = new Intl.DateTimeFormat(language, {
        timeZone: timezone, hour: "2-digit", minute: "2-digit", hourCycle: "h23",
      });
      const day = new Intl.DateTimeFormat(language, { timeZone: timezone, day: "2-digit", month: "2-digit" });
      if (sleepBars) {
        const { points, sessions } = sleepBars;
        const chart = new Chart(element, {
          type: "bar",
          data: {
            labels: points.map(point => date.format(Date.parse(point.at))),
            datasets: [
              { skipNull: true, label: copy.dailySleep, data: points.map(point => point.value),
                backgroundColor: theme === "venom-light" ? "#6d28d9" : "#b39aff" },
              ...sessions.map((data, index) => ({
                skipNull: true, label: copy.sleepNight + " " + (index + 1), data,
                backgroundColor: theme === "venom-light" ? "#047857" : "#34d399",
              })),
            ],
          },
          options: {
            onClick: (_, elements) => {
              const point = points[elements[0]?.index];
              if (point?.day && point.value != null) onDay?.(point.day);
            },
            animation: false, maintainAspectRatio: false,
            datasets: { bar: { borderRadius: 3, maxBarThickness: 26 } },
            interaction: { mode: "index", intersect: false },
            plugins: {
              legend: { display: false },
              tooltip: { callbacks: { label: item =>
                item.dataset.label + " · " + formatValue(item.parsed.y ?? 0, "min", language) } },
            },
            scales: {
              x: { grid: { display: false }, ticks: { color: axis, maxRotation: 0, maxTicksLimit: 7 } },
              y: { beginAtZero: true, grid: { color: grid },
                ticks: { color: axis, maxTicksLimit: 5, stepSize: 60,
                  callback: value => formatValue(Number(value), "min", language) } },
            },
          },
        });
        destroyChart = () => chart.destroy();
        return;
      }
      const datasets = series.map(item => {
        const color = colors[item.source];
        return {
          data: graphPoints(item, period, bar, dayAxis),
          label: activitySourceLabel(item, copy),
          borderColor: color,
          backgroundColor: color,
          borderWidth: bar ? 0 : 2,
          borderRadius: 2,
          borderDash: item.source === "android" ? [3, 3] : item.source === "archive" ? [7, 3] : [],
          pointStyle: item.source === "android" ? "rectRot" as const : item.source === "archive" ? "rect" as const : "circle" as const,
          pointRadius: bar ? 0 : 2,
          pointHoverRadius: 5,
          maxBarThickness: 26,
          showLine: metric !== "spo2" || period !== "24h",
          tension: 0,
          spanGaps: false,
        };
      });
      const bounds = datasets.flatMap(dataset => dataset.data.flatMap(point =>
        [point.low, point.high].filter((value): value is number => typeof value === "number")));
      const timestamps = new Set(datasets.flatMap(dataset => dataset.data.map(point => point.x)));
      const singleTimestamp = !dayAxis && metric === "heart_rate" && timestamps.size === 1 ? [...timestamps][0] : undefined;
      const margin = ({ "24h": 12, "7d": 84, "30d": 360, "90d": 1080, all: 720 }[period]) * hour;
      const config: ChartConfiguration = {
        type: bar ? "bar" : "line",
        data: { datasets },
        plugins: bar ? [] : [measurementRange(datasets)],
        options: {
          animation: false,
          parsing: false,
          maintainAspectRatio: false,
          interaction: { mode: "nearest", axis: "x", intersect: false },
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: {
              title: items => items.length ? date.format((items[0].raw as ChartPoint).timestamp ?? items[0].parsed.x ?? 0) : "",
              label: context => {
                const value = context.parsed.y;
                const point = context.raw as ChartPoint;
                const lines = [context.dataset.label + " · " +
                  (value === null ? copy.noValue : formatValue(value, unit ?? "", language))];
                if (point.low != null && point.high != null && point.low < point.high) {
                  lines.push(formatValue(point.low, unit ?? "", language) + " – " +
                    formatValue(point.high, unit ?? "", language));
                }
                if (point.coverage) lines.push(copy.coverage + " · " + point.coverage);
                else if (point.count) lines.push(copy.daySamples + " · " + point.count);
                if (point.partial) lines.push(copy.partial);
                return lines;
              },
            } },
          },
          scales: {
            x: {
              type: "linear", offset: dayAxis ? false : bar, grid: { display: Boolean(dayAxis), color: grid },
              min: dayAxis?.start ?? (singleTimestamp === undefined ? undefined : singleTimestamp - margin),
              max: dayAxis?.end ?? (singleTimestamp === undefined ? undefined : singleTimestamp + margin),
              afterBuildTicks: scale => {
                if (dayAxis) scale.ticks = dayAxis.ticks.map(value => ({ value }));
              },
              ticks: {
                color: axis, maxTicksLimit: 5, maxRotation: 0, autoSkip: !dayAxis,
                callback: value => dayAxis ? [clock.format(Number(value)), day.format(Number(value))] : date.format(Number(value)),
              },
            },
            y: {
              beginAtZero: bar,
              suggestedMin: bounds.length ? Math.min(...bounds) : undefined,
              suggestedMax: bounds.length ? Math.max(...bounds) : undefined,
              grid: { color: grid },
              ticks: { color: axis, maxTicksLimit: 5, callback: value => formatValue(Number(value), unit ?? "", language) },
            },
          },
        },
      };
      const chart = new Chart(element, config);
      destroyChart = () => chart.destroy();
    }).catch(() => undefined);
    return () => { cancelled = true; destroyChart?.(); };
  }, [bar, copy, dayAxis, language, metric, onDay, period, series, sleepBars, theme, timezone, unit]);
  return <canvas ref={canvas} role="img" aria-label={copy.metrics[metric]} />;
}

export function SleepTimeline({ session, copy, language, timezone }: {
  session: SleepSession;
  copy: ActivityCopy;
  language: string;
  timezone: string;
}) {
  const segments = sleepSegments(session);
  const date = new Intl.DateTimeFormat(language, { timeZone: timezone, day: "numeric", month: "short" });
  const hour = new Intl.DateTimeFormat(language, { timeZone: timezone, hour: "2-digit", minute: "2-digit" });
  const from = new Date(session.start);
  const to = new Date(session.end);
  const activeStages = Array.from(new Set(segments.map(segment => segment.stage)));
  return (
    <div className="space-y-2 border-t border-theme pt-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h3 className="text-sm font-semibold text-theme-primary">{copy.lastSession}</h3>
        <span className="text-xs text-theme-secondary">{activitySourceLabel(session, copy)} · {date.format(to)}</span>
      </div>
      {session.stages.length > 0 && segments.length > 0 ? (
        <>
          <div className="flex h-3 overflow-hidden rounded-full bg-theme-overlay" role="img" aria-label={copy.phases}>
            {segments.map(segment => (
              <span key={segment.start} className={stageStyles[segment.stage] ?? stageStyles.unknown}
                style={{ width: segment.width + "%" }} title={stageName(segment.stage, copy)} />
            ))}
          </div>
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-theme-secondary" aria-hidden="true">
            {activeStages.map(stage => <span key={stage} className="inline-flex items-center gap-1">
              <span className={"size-2 rounded-full " + (stageStyles[stage] ?? stageStyles.unknown)} />
              {stageName(stage, copy)}
            </span>)}
          </div>
          <details className="text-sm text-theme-secondary">
            <summary className="w-fit cursor-pointer py-1 text-theme-primary">{copy.phases}</summary>
            <ol className="max-h-48 space-y-1 overflow-y-auto pt-2">
              {segments.map(segment => <li key={segment.start} className="flex flex-wrap justify-between gap-x-2">
                <span>{hour.format(segment.start)} – {hour.format(segment.end)}</span>
                <span>{stageName(segment.stage, copy)}</span>
              </li>)}
            </ol>
          </details>
        </>
      ) : <p className="text-sm text-theme-secondary">{copy.noStages}</p>}
      <p className="flex flex-wrap justify-between gap-x-2 text-xs text-theme-secondary">
        <span className="tabular-nums">{hour.format(from)} – {hour.format(to)}</span>
        {session.value !== null && <span>{formatValue(session.value, "min", language)}</span>}
        {session.source === "archive" && session.score != null && <span>{copy.score} · {session.score}</span>}
      </p>
    </div>
  );
}
