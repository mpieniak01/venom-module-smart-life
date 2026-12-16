import { useState } from "react";

import { Button } from "@/components/ui/button";

import type { Copy } from "./copy";

export type DownloadDay = {
  date: string;
  requests: number;
  added: number;
  errors: number;
  limited: number;
};

const metrics = {
  requests: "bg-sky-500",
  added: "bg-emerald-500",
  errors: "bg-amber-500",
} as const;
const series = ["requests", "added", "errors"] as const;

export function DownloadHistory({ days, copy }: { days: DownloadDay[]; copy: Copy }) {
  const [period, setPeriod] = useState<7 | 30>(7);
  const rows = days.slice(-period);
  const sum = (key: keyof Omit<DownloadDay, "date">) => rows.reduce((n, row) => n + row[key], 0);
  const range = rows[0].date + " – " + rows[rows.length - 1].date;

  return <section aria-label={copy.trends} className="space-y-2 border-t border-theme pt-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h4 className="font-medium">{copy.trends}</h4>
      <div className="flex gap-1">
        {([7, 30] as const).map(n => <Button key={n} size="sm" aria-pressed={period === n}
          variant={period === n ? "secondary" : "ghost"} onClick={() => setPeriod(n)}>
          {n === 7 ? copy.week : copy.month}
        </Button>)}
      </div>
    </div>
    <div className="grid gap-3 sm:grid-cols-3">
      {series.map(key => {
        const maximum = Math.max(1, ...rows.map(row => row[key]));
        const label = copy[key] + " · " + sum(key);
        return <figure key={key} className="min-w-0">
          <figcaption className="flex flex-wrap items-baseline justify-between gap-1 text-xs tabular-nums">
            <strong>{label}</strong>
            {key === "errors" && <span className="text-theme-secondary">{copy.limits} · {sum("limited")}</span>}
          </figcaption>
          <div role="img" aria-label={label + " · " + range}
            className="mt-2 flex h-14 items-end justify-around gap-0.5 border-b border-theme bg-theme-overlay">
            {rows.map(row => <span key={row.date} className="flex h-full flex-1 items-end justify-center"
              title={row.date + " · " + row[key] + (key === "errors" ? " · HTTP 429 × " + row.limited : "")}>
              {row[key] > 0 && <span className={"min-h-px w-full max-w-5 rounded-t-sm " + metrics[key]}
                style={{ height: (100 * row[key] / maximum) + "%" }} />}
            </span>)}
          </div>
          <div className="mt-1 flex justify-between text-xs tabular-nums text-theme-secondary">
            <span>{rows[0].date}</span><span>{rows[rows.length - 1].date}</span>
          </div>
        </figure>;
      })}
    </div>
    <details>
      <summary className="cursor-pointer py-1">{copy.daily}</summary>
      <div className="max-h-60 overflow-auto">
        <table aria-label={copy.daily} className="w-full text-right text-xs tabular-nums">
          <thead className="sticky top-0 bg-theme-surface">
            <tr>{(["day", ...series, "limits"] as const).map(key =>
              <th key={key} scope="col" className="p-2 first:text-left">{copy[key]}</th>)}</tr>
          </thead>
          <tbody>{rows.map(row => <tr key={row.date} className="border-t border-theme">
            <th scope="row" className="whitespace-nowrap p-2 text-left font-normal">{row.date}</th>
            {([...series, "limited"] as const).map(key => <td key={key} className="p-2">{row[key]}</td>)}
          </tr>)}</tbody>
        </table>
      </div>
    </details>
    <p className="text-xs text-theme-secondary">{copy.historyNote}</p>
  </section>;
}
