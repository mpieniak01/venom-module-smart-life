"use client";

import { useState } from "react";
import { activityCopy, activityMetrics, type ActivityMetric, type SyncReport, type SyncRow } from "./activity-data";

const translations = {
  pl: {
    title: "Diagnostyka synchronizacji",
    empty: "Oczekiwanie na pierwszą paczkę z telefonu po włączeniu diagnostyki.",
    help: "Ostatnie 32 paczki, niezależnie od filtrów wykresów. Zapis obejmuje aktualizacje. Znak ? oznacza nieznane pole. Kreska oznacza brak informacji.",
    batch: "Paczka",
    latest: "Najnowsza",
    type: "Typ i źródło",
    raw: "Telefon przed / po filtrze",
    received: "Odebrano",
    recognized: "Rozpoznano",
    saved: "Zapisano",
    skipped: "Pominięto",
    view: "Widok w Venomie",
    dates: "Pierwsza i ostatnia próbka",
    other: "Inne źródło",
    unknown: "Nieznany typ",
    missing: "Brak identyfikatora lub wartości",
    removed: "Wcześniej usunięte",
    duplicate: "Duplikat lub starsza wersja",
    error: "Błąd odczytu",
    denied: "Brak uprawnień",
    filtered: "Odfiltrowano na telefonie",
    outside: "Poza zakresem telefonu",
    last: "Ostatnia na telefonie",
    none: "Bez wykresu",
    fields: "Pola i uwagi",
    limit: "Przekroczono limit typów. Raport jest częściowy.",
    daily: "Suma dzienna",
    noData: "Bez rekordów w paczce",
  },
  en: {
    title: "Sync diagnostics",
    empty: "Waiting for the first phone delivery since diagnostics were enabled.",
    help: "Last 32 deliveries, independent of chart filters. Writes include updates. ? marks unknown fields. A dash means no information.",
    batch: "Delivery",
    latest: "Latest",
    type: "Type and source",
    raw: "Phone before / after filter",
    received: "Received",
    recognized: "Recognized",
    saved: "Written",
    skipped: "Skipped",
    view: "Venom view",
    dates: "First and last sample",
    other: "Other source",
    unknown: "Unknown type",
    missing: "Missing ID or value",
    removed: "Previously deleted",
    duplicate: "Duplicate or older version",
    error: "Read error",
    denied: "Permission denied",
    filtered: "Filtered on phone",
    outside: "Outside phone window",
    last: "Latest on phone",
    none: "No chart",
    fields: "Fields and notes",
    limit: "Type limit exceeded. Partial report.",
    daily: "Daily total",
    noData: "No records in delivery",
  },
  de: {
    title: "Synchronisationsdiagnose",
    empty: "Warten auf das erste Datenpaket seit Aktivierung der Diagnose.",
    help: "Letzte 32 Pakete unabhängig von Diagrammfiltern. Schreibvorgänge enthalten Änderungen. ? markiert unbekannte Felder. Ein Strich bedeutet keine Angabe.",
    batch: "Paket",
    latest: "Neueste",
    type: "Typ und Quelle",
    raw: "Telefon vor / nach Filter",
    received: "Empfangen",
    recognized: "Erkannt",
    saved: "Gespeichert",
    skipped: "Übersprungen",
    view: "Venom-Ansicht",
    dates: "Erste und letzte Probe",
    other: "Andere Quelle",
    unknown: "Unbekannter Typ",
    missing: "ID oder Wert fehlt",
    removed: "Bereits gelöscht",
    duplicate: "Duplikat oder ältere Version",
    error: "Lesefehler",
    denied: "Keine Berechtigung",
    filtered: "Auf dem Telefon gefiltert",
    outside: "Außerhalb des Telefonzeitraums",
    last: "Letzte auf dem Telefon",
    none: "Kein Diagramm",
    fields: "Felder und Hinweise",
    limit: "Typenlimit überschritten. Teilbericht.",
    daily: "Tagessumme",
    noData: "Keine Datensätze im Paket",
  },
};

export function SyncDiagnostics({ reports, language, timezone }: {
  reports: SyncReport[]; language: string; timezone: string;
}) {
  const [selected, setSelected] = useState("");
  const t = translations[language === "pl" || language === "de" ? language : "en"];
  const copy = activityCopy(language);
  const date = new Intl.DateTimeFormat(language, { timeZone: timezone, dateStyle: "short", timeStyle: "medium" });
  const stamp = (value: string) => date.format(new Date(value));
  const pinned = reports.find(item => item.at === selected);
  const report = pinned ?? reports[0];
  function view(row: SyncRow) {
    const metric = row.metric?.replace(/_sample$/, "") as ActivityMetric;
    if (metric === undefined) return t.unknown;
    if (row.metric === "workout") return copy.workouts;
    return activityMetrics.includes(metric) ? copy.metrics[metric] : t.none;
  }
  function notes(r: SyncRow) {
    const stale = r.recognized - r.saved - r.deleted;
    return [
      r.denied && t.denied, r.error && t.error,
      r.raw != null && r.filtered != null && r.raw > r.filtered && t.filtered + " · " + (r.raw - r.filtered),
      r.outside != null && r.outside > 0 && t.outside + " · " + r.outside,
      r.raw_latest && t.last + " · " + stamp(r.raw_latest),
      !r.received && t.noData,
      r.received > r.recognized && (r.metric && r.key !== "deleted_records" ? t.missing : t.unknown) + " · " + (r.received - r.recognized),
      r.deleted > 0 && t.removed + " · " + r.deleted,
      stale > 0 && t.duplicate + " · " + stale,
    ].filter(Boolean).join(" / ");
  }
  const totals = (["received", "recognized", "saved", "skipped"] as const).map(key => (
    <div key={key} className="rounded-lg border border-white/10 px-3 py-2">
      <dt className="text-xs text-theme-secondary">{t[key]}</dt>
      <dd className="text-lg font-semibold tabular-nums">{report?.rows.reduce((n, r) =>
        n + (key === "skipped" ? r.received - r.saved : r[key]), 0)}</dd>
    </div>
  ));
  return <details className="glass-panel min-w-0 rounded-xl p-3 text-sm text-theme-primary">
    <summary className="cursor-pointer font-semibold">{t.title}
      {report && <span className="ml-3 text-xs font-normal text-theme-secondary">#{report.sequence} · {stamp(report.at)}</span>}
    </summary>
    {!report ? <p className="pt-3">{t.empty}</p> : <div className="mt-3 space-y-3">
      <p className="text-xs text-theme-secondary">{t.help}</p>
      <label className="flex flex-wrap items-center gap-2">{t.batch}
        <select className="max-w-full rounded-lg border border-white/20 bg-slate-950 p-2 text-white"
          value={pinned?.at ?? ""} onChange={event => setSelected(event.target.value)}>
          <option value="">{t.latest} · #{reports[0].sequence}</option>
          {reports.map(item => <option key={item.at} value={item.at}>#{item.sequence} · {stamp(item.at)}</option>)}
        </select>
      </label>
      {report.truncated && <p role="status">{t.limit}</p>}
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">{totals}</dl>
      <div className="overflow-x-auto">
        <table aria-label={t.title} className="w-full text-left text-xs tabular-nums">
          <thead className="text-theme-secondary"><tr>
            {[t.type,t.raw,t.received,t.recognized,t.saved,t.skipped,t.view,t.dates,t.fields].map(label =>
              <th className="p-2" key={label} scope="col">{label}</th>)}
          </tr></thead>
          <tbody>{report.rows.map((r, i) => <tr key={i} className="border-t border-white/10 align-top">
            <th className="p-2" scope="row"><code className="break-all">{r.key}</code>
              {r.key.startsWith("daily_totals.") && <div>{t.daily}</div>}
              {Object.entries(r.origins).map(([source, count]) => <div key={source} className="whitespace-nowrap font-normal text-theme-secondary">
                {source === "mi_fitness" ? "Mi Fitness" : source === "android" ? "Android" : t.other} · {count}</div>)}
            </th>
            <td className="whitespace-nowrap p-2">{r.raw ?? "—"} / {r.filtered ?? "—"}</td>
            {[r.received,r.recognized,r.saved,r.received-r.saved].map((n,j) => <td key={j} className="p-2">{n}</td>)}
            <td className="p-2">{view(r)}</td>
            <td className="whitespace-nowrap p-2">{r.first ? stamp(r.first) : "—"}
              {r.last && r.first !== r.last && <div>{stamp(r.last)}</div>}</td>
            <td className="min-w-44 p-2">{notes(r)}
              <div className="break-all font-mono text-theme-secondary">{r.fields.join(", ")}</div></td>
          </tr>)}</tbody>
        </table>
      </div>
    </div>}
  </details>;
}
