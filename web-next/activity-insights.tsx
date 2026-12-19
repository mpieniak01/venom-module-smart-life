"use client";

import { Activity, CalendarDays, Footprints, Moon, Smartphone, Sunrise } from "lucide-react";

type Values = Record<string, number | null>;
export type Insights = {
  screen: Values;
  recovery: Values;
  load: Values;
  habits: Values;
  gaps: Values;
  steps: number | null;
  bedSpread: number | null;
  wakeSpread: number | null;
  nights: number;
  lastEvent: number;
};

const words = {
  pl: ["Rytm dnia", "Ostatnie 24 godziny", "Aktywność cyfrowa", "Czas ekranu", "Odblokowania", "Średnia sesja",
    "Rytm dobowy", "Sen", "Ostatnie odblokowanie przed snem", "Pierwsze po śnie", "Rozrzut pobudek · 7 dni",
    "Regeneracja", "Głęboki", "Lekki", "REM", "Tętno we śnie", "SpO₂ we śnie",
    "Bezruch", "Najdłuższa przerwa", "Przerwy ≥ 60 min", "Dzisiejsze kroki", "Najdłuższa przerwa w krokach poza snem",
    "Obciążenie organizmu", "Średnie tętno", "Średni stres", "Sen", "Nawyki", "kroków dziennie", "Pon. – pt.", "Sob. – niedz.",
    "Dni z danymi", "Odblokowania w nocy", "Ekran", "Zamknięte sesje", "28 pełnych dni", "Próbki z krokami", "Wybudzenia ekranu", "Czas po odblokowaniu", "Rozrzut zasypiania · 7 dni", "Nocy z danymi", "Średnia przerwa"],
  en: ["Daily rhythm", "Last 24 hours", "Digital activity", "Screen time", "Unlocks", "Avg. session after unlock",
    "Body clock", "Sleep", "Last unlock before sleep", "First after sleep", "Wake time range · 7 days",
    "Recovery", "Deep", "Light", "REM", "Sleeping heart rate", "Sleeping SpO₂",
    "Inactivity", "Longest gap", "Gaps ≥ 60 min", "Steps today", "Gaps between steps outside sleep",
    "Body load", "Mean heart rate", "Mean stress", "Sleep", "Habits", "steps per day", "Mon – Fri", "Sat – Sun",
    "Days with data", "Night unlocks", "Last event", "Closed sessions", "Last 28 full days", "Step samples", "Screen wakes", "Unlocked time", "Bedtime range · 7 days", "Nights recorded", "Mean gap"],
  de: ["Tagesrhythmus", "Letzte 24 Stunden", "Digitale Aktivität", "Bildschirmzeit", "Entsperrungen", "Ø Sitzung nach Entsperrung",
    "Innere Uhr", "Schlaf", "Letzte Entsperrung davor", "Erste danach", "Aufwachspanne · 7 Tage",
    "Erholung", "Tief", "Leicht", "REM", "Schlafpuls", "SpO₂ im Schlaf",
    "Inaktivität", "Längste Pause", "Pausen ≥ 60 Min.", "Schritte heute", "Schrittpausen außerhalb des Schlafs",
    "Körperbelastung", "Mittlerer Puls", "Mittlerer Stress", "Schlaf", "Gewohnheiten", "Schritte pro Tag", "Mo – Fr", "Sa – So",
    "Tage mit Daten", "Nachts entsperrt", "Letztes Ereignis", "Beendete Sitzungen", "Letzte 28 volle Tage", "Schrittproben", "Bildschirm aktiviert", "Entsperrte Zeit", "Schlafbeginn · 7 Tage", "Nächte mit Daten", "Mittlere Pause"],
};

export function DailyInsights({ data, language, timezone }: { data: Insights; language: string; timezone: string }) {
  const t = words[language === "pl" || language === "de" ? language : "en"];
  const { screen: s, recovery: r, gaps: g, habits: h, load } = data;
  const time = new Intl.DateTimeFormat(language, { hour: "2-digit", minute: "2-digit", timeZone: timezone, hourCycle: "h23" });
  const clock = (v: number | null) => v == null ? "—" : time.format(v * 1000);
  const number = (v: number | null, unit = "") => v == null ? "—" : v.toLocaleString(language) + unit;
  const duration = (v: number | null) => v == null ? "—" : v < 60 ? Math.round(v) + " min" : Math.floor(v / 60) + " h " + Math.round(v % 60) + " min";
  const steps = (v: number | null) => v == null ? "—" : number(Math.round(v));
  const card = (name: string, Icon: typeof Moon, color: string, value: string, caption: string, rows: [string, string][]) =>
    <article className="glass-panel flex min-w-0 flex-col gap-3 rounded-2xl p-4" aria-label={name}>
      <h3 className="flex items-center gap-2 text-sm font-semibold text-theme-primary">
        <Icon size={18} className={color} aria-hidden />{name}
      </h3>
      <div>
        <div className="text-xl font-semibold tabular-nums text-theme-primary">{value}</div>
        <p className="text-xs text-theme-secondary">{caption}</p>
      </div>
      <dl className="mt-auto space-y-1.5 border-t border-white/10 pt-3 text-xs">
        {rows.map(([key, val]) => <div key={key} className="flex items-baseline justify-between gap-2">
          <dt className="text-theme-secondary">{key}</dt>
          <dd className="shrink-0 font-medium tabular-nums text-theme-primary">{val}</dd>
        </div>)}
      </dl>
    </article>;
  return <section aria-label={t[0]} className="space-y-3">
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <h2 className="font-semibold text-theme-primary">{t[0]}</h2>
      <span className="text-xs text-theme-secondary">{t[1]} · {t[32]} {new Intl.DateTimeFormat(language,
        { day: "numeric", month: "short", timeZone: timezone }).format(data.lastEvent * 1000)} {clock(data.lastEvent)}</span>
    </div>
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {card(t[2], Smartphone, "text-sky-400", duration(s.minutes), t[3]+" · "+t[33],
        [[t[36], number(s.wakes)], [t[37], duration(s.unlocked)], [t[4], number(s.unlocks)], [t[5], s.session == null ? "—" : Math.floor(s.session/60)+" min "+Math.floor(s.session%60)+" s"], [t[31], number(s.night)]])}
      {card(t[6], Sunrise, "text-amber-400", r.start ? clock(r.start)+" – "+clock(r.end) : "—", t[7],
        [[t[8], clock(s.last)], [t[9], clock(s.first)], [t[38], duration(data.bedSpread)], [t[10], duration(data.wakeSpread)], [t[39], number(data.nights)]])}
      {card(t[11], Moon, "text-violet-400", duration(r.minutes), t[7],
        [[t[12], duration(r.deep)], [t[13], duration(r.light)], [t[14], duration(r.rem)],
          [t[15], number(r.heart_rate, " bpm")], [t[16], number(r.spo2, "%")]])}
      {card(t[17], Footprints, "text-cyan-400", duration(g.longest), t[21],
        [[t[19], number(g.breaks)], [t[40], duration(g.typical)], [t[35], number(g.intervals)]])}
      {card(t[22], Activity, "text-rose-400", number(load.heart_rate, " bpm"), t[23],
        [[t[24], number(load.stress)], [t[20], steps(data.steps)], [t[25], duration(r.minutes)]])}
      {card(t[26], CalendarDays, "text-emerald-400", steps(h.average), t[27]+" · "+t[34],
        [[t[28], steps(h.weekday)], [t[29], steps(h.weekend)], [t[30], number(h.days)+" / 28"]])}
    </div>
  </section>;
}
