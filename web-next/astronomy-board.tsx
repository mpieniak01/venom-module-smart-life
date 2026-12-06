"use client";

import { ChevronLeft, ChevronRight, Moon, Sun } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

import { api } from "./devices";
import { MoonDisc } from "./moon-disc";
import moonSurface from "./moon-surface.json";
import sunSurface from "./sun-surface.json";
import { localWeatherDay, weatherCopy } from "./weather-data";

type Body = "sun" | "moon";
type Mode = "twilight" | "magic";
type EventPair = { rise: number | null; set: number | null };
type BandName = "day" | "night" | "astronomical" | "nautical" | "civil" | "golden" | "blue";
type AstroDay = {
  day: string;
  timezone: string;
  start: number;
  end: number;
  step_minutes: number;
  positions: { sun: [number, number, number][]; moon: [number, number, number, number, number, number][] };
  crossings: Record<"horizon" | "astronomical" | "nautical" | "civil" | "blue" | "golden", EventPair>;
  bands: Record<Mode, { kind: BandName; start: number; end: number }[]>;
  daylight_minutes: number;
  night_minutes: number;
  transit: { time: number; altitude: number };
  moon: EventPair;
  phases: { time: number; code: number }[];
  seasons: { time: number; code: number }[];
};

const labels = {
  pl: {
    sun: "Słońce", moon: "Księżyc", twilight: "Zmierzchy", magic: "Złota i niebieska godzina",
    date: "Data astronomiczna", time: "Godzina na osi doby", now: "Teraz", previous: "Poprzedni dzień",
    next: "Następny dzień", morning: "Rano", evening: "Wieczorem", day: "Dzień", night: "Noc",
    horizon: "Wschód / zachód Słońca", civil: "Cywilny", nautical: "Nautyczny", astronomical: "Astronomiczny",
    blue: "Niebieska godzina", golden: "Złota godzina", altitude: "Wysokość", azimuth: "Azymut",
    distance: "Odległość od Ziemi", light: "Oświetlenie", age: "Wiek Księżyca", transit: "Kulminacja",
    sunImage: "Ujęcie archiwalne", moonMap: "Mapa powierzchni z NASA", moonLighting: "Oświetlenie wyliczane dla Bemowa",
    rise: "Wschód", set: "Zachód", shadow: "Cień na 1 m wysokości", future: "Nadchodzące zdarzenia",
    loading: "Obliczam pozycje Słońca i Księżyca…", error: "Szczegóły astronomiczne są chwilowo niedostępne.",
    seasons: ["Równonoc wiosenna", "Przesilenie letnie", "Równonoc jesienna", "Przesilenie zimowe"],
  },
  en: {
    sun: "Sun", moon: "Moon", twilight: "Twilight", magic: "Golden and blue hour",
    date: "Astronomy date", time: "Time on the day timeline", now: "Now", previous: "Previous day",
    next: "Next day", morning: "Morning", evening: "Evening", day: "Day", night: "Night",
    horizon: "Sunrise / sunset", civil: "Civil", nautical: "Nautical", astronomical: "Astronomical",
    blue: "Blue hour", golden: "Golden hour", altitude: "Altitude", azimuth: "Azimuth",
    distance: "Distance from Earth", light: "Illumination", age: "Moon age", transit: "Solar noon",
    sunImage: "Archival image", moonMap: "NASA surface map", moonLighting: "Illumination calculated for Bemowo",
    rise: "Rise", set: "Set", shadow: "Shadow per 1 m of height", future: "Upcoming events",
    loading: "Calculating Sun and Moon positions…", error: "Detailed astronomy is temporarily unavailable.",
    seasons: ["March equinox", "June solstice", "September equinox", "December solstice"],
  },
  de: {
    sun: "Sonne", moon: "Mond", twilight: "Dämmerung", magic: "Goldene und blaue Stunde",
    date: "Astronomisches Datum", time: "Uhrzeit auf der Zeitleiste", now: "Jetzt", previous: "Vorheriger Tag",
    next: "Nächster Tag", morning: "Morgens", evening: "Abends", day: "Tag", night: "Nacht",
    horizon: "Sonnenaufgang / Sonnenuntergang", civil: "Bürgerlich", nautical: "Nautisch", astronomical: "Astronomisch",
    blue: "Blaue Stunde", golden: "Goldene Stunde", altitude: "Höhe", azimuth: "Azimut",
    distance: "Entfernung von der Erde", light: "Beleuchtung", age: "Mondalter", transit: "Sonnenhöchststand",
    sunImage: "Archivaufnahme", moonMap: "Oberflächenkarte der NASA", moonLighting: "Beleuchtung für Bemowo berechnet",
    rise: "Aufgang", set: "Untergang", shadow: "Schatten bei 1 m Höhe", future: "Nächste Ereignisse",
    loading: "Sonnen- und Mondpositionen werden berechnet…", error: "Astronomische Details sind derzeit nicht verfügbar.",
    seasons: ["Frühlings-Tagundnachtgleiche", "Sommersonnenwende", "Herbst-Tagundnachtgleiche", "Wintersonnenwende"],
  },
};

const colors: Record<BandName, string> = {
  night: "bg-slate-950", astronomical: "bg-indigo-950", nautical: "bg-indigo-800",
  civil: "bg-indigo-500", blue: "bg-sky-600", golden: "bg-amber-500", day: "bg-teal-500",
};
const minDate = "1851-01-01";
const maxDate = "2148-12-31";

function shiftDate(date: string, days: number) {
  const instant = new Date(date + "T12:00:00Z");
  instant.setUTCDate(instant.getUTCDate() + days);
  return instant.toISOString().slice(0, 10);
}

export function AstronomyBoard({ language, revision, fallback }: {
  language: string; revision: number; fallback: ReactNode;
}) {
  const copy = labels[language as keyof typeof labels] ?? labels.en;
  const weather = weatherCopy(language);
  const [picked, setPicked] = useState<string>();
  const [now, setNow] = useState(Date.now);
  const today = localWeatherDay(now, "Europe/Warsaw");
  const day = picked ?? today;
  useEffect(() => {
    const updateDay = () => {
      const current = Date.now();
      setNow(previous => localWeatherDay(current, "Europe/Warsaw") ===
        localWeatherDay(previous, "Europe/Warsaw") ? previous : current);
    };
    updateDay();
    const timer = window.setInterval(updateDay, 30_000);
    document.addEventListener("visibilitychange", updateDay);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", updateDay);
    };
  }, [revision]);
  const [body, setBody] = useState<Body>("moon");
  const [mode, setMode] = useState<Mode>("twilight");
  const [selection, select] = useState<{ day: string; index: number }>();
  const [response, setResponse] = useState<{ day: string; data?: AstroDay; stale?: boolean }>();
  const data = response?.day === day ? response.data : undefined;
  useEffect(() => {
    const controller = new AbortController();
    void fetch(api + "/weather/astronomy?" + new URLSearchParams({ day }), {
      cache: "no-store", signal: controller.signal,
    }).then(async result => {
      if (!result.ok) throw new Error("Astronomy unavailable");
      const data = await result.json() as AstroDay;
      if (data.day !== day || !data.positions?.sun.length || !data.positions?.moon.length) {
        throw new Error("Astronomy response missing positions");
      }
      if (!controller.signal.aborted) setResponse({ day, data });
    }).catch(() => {
      if (!controller.signal.aborted) setResponse(previous => previous?.day === day && previous.data
        ? { ...previous, stale: true } : { day });
    });
    return () => controller.abort();
  }, [day, revision]);
  const chooseDay = (next: string) => {
    if (/^\d{4}-\d{2}-\d{2}$/.test(next) && next >= minDate && next <= maxDate) setPicked(next);
  };
  const button = (selected: boolean) => selected ? "secondary" : "outline";
  const controls = <div className="flex flex-wrap items-end gap-2">
    <Button type="button" className="size-11" variant="outline" aria-label={copy.previous}
      disabled={day <= minDate} onClick={() => chooseDay(shiftDate(day, -1))}><ChevronLeft /></Button>
    <label className="grid gap-1 text-xs text-theme-secondary">
      {copy.date}
      <input className="min-h-11 rounded-xl border border-theme bg-theme-overlay-strong px-2 text-sm text-theme-primary"
        type="date" min={minDate} max={maxDate} value={day} onChange={e => chooseDay(e.currentTarget.value)}
        onInput={e => chooseDay(e.currentTarget.value)} />
    </label>
    <Button type="button" className="size-11" variant="outline" aria-label={copy.next}
      disabled={day >= maxDate} onClick={() => chooseDay(shiftDate(day, 1))}><ChevronRight /></Button>
    <Button type="button" className="h-11" variant="ghost" onClick={() => { setNow(Date.now()); setPicked(undefined); select(undefined); }}>
      {copy.now}
    </Button>
  </div>;
  if (!data) return <>
    <div id="smart-life-astronomy" className="glass-panel scroll-mt-24 rounded-2xl p-4">
      {controls}
      <p className="mt-2 text-sm text-theme-secondary" role="status">{response?.day === day ? copy.error : copy.loading}</p>
    </div>
    {fallback}
  </>;

  const clock = new Intl.DateTimeFormat(language, { timeZone: data.timezone, hour: "2-digit", minute: "2-digit" });
  const sliderClock = data.end - data.start === 86_400_000 ? clock : new Intl.DateTimeFormat(language, {
    timeZone: data.timezone, hour: "2-digit", minute: "2-digit", timeZoneName: "shortOffset",
  });
  const calendar = new Intl.DateTimeFormat(language, { timeZone: data.timezone, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const number = (value: number, precision = 0) => new Intl.NumberFormat(language, { maximumFractionDigits: precision }).format(value);
  const formatTime = (time: number | null) => time === null ? "—" : clock.format(time);
  const span = (start: number | null, end: number | null) =>
    start === null || end === null ? "—" : formatTime(start) + " – " + formatTime(end);
  const duration = (mins: number) => Math.floor(mins / 60) + " h " + mins % 60 + " min";
  const step = data.step_minutes * 60_000;
  const max = data.positions.sun.length - 1;
  const initial = day === today ? Math.floor((now - data.start) / step) : Math.floor(max / 2);
  const index = Math.max(0, Math.min(max, selection?.day === day ? selection.index : initial));
  const selectedAt = data.start + index * step;
  const upcoming = (body === "moon" ? data.phases : data.seasons).filter(event => event.time >= selectedAt);
  const [sunAltitude, sunAzimuth, sunDistance] = data.positions.sun[index];
  const [moonAltitude, moonAzimuth, moonDistance, illumination, age, phase] = data.positions.moon[index];
  const { horizon, astronomical, nautical, civil, blue, golden } = data.crossings;
  const eventRows = mode === "twilight"
    ? [[copy.horizon, formatTime(horizon.rise), formatTime(horizon.set)],
      ...([[copy.civil, civil], [copy.nautical, nautical], [copy.astronomical, astronomical]] as [string, EventPair][])
        .map(([name, p]) => [name, formatTime(p.rise), formatTime(p.set)])]
    : [[copy.golden, span(blue.rise, golden.rise), span(golden.set, blue.set)],
      [copy.blue, span(civil.rise, blue.rise), span(blue.set, civil.set)]];
  const details = body === "moon"
    ? [[copy.altitude, number(moonAltitude, 1) + "°"], [copy.azimuth, number(moonAzimuth, 1) + "°"],
      [copy.distance, number(moonDistance) + " km"], [copy.age, number(age, 1) + " d"],
      [copy.rise, formatTime(data.moon.rise)], [copy.set, formatTime(data.moon.set)]]
    : [[copy.altitude, number(sunAltitude, 1) + "°"], [copy.azimuth, number(sunAzimuth, 1) + "°"],
      [copy.distance, number(sunDistance, 5) + " au"],
      [copy.transit, formatTime(data.transit.time) + " · " + number(data.transit.altitude, 1) + "°"],
      [copy.rise, formatTime(horizon.rise)], [copy.set, formatTime(horizon.set)],
      [copy.shadow, sunAltitude > 0 ? number(1 / Math.tan(sunAltitude * Math.PI / 180), 2) + " m" : "—"]];
  const percent = (time: number) => (time - data.start) / (data.end - data.start) * 100;
  return <section id="smart-life-astronomy" aria-label={weather.astronomy}
    className="glass-panel min-w-0 scroll-mt-24 space-y-4 rounded-2xl p-4 sm:p-5">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h3 className="text-lg font-semibold text-theme-primary">{weather.astronomy}</h3>
        <p className="text-xs text-theme-secondary">Bemowo · JPL DE440s</p>
      </div>
      {controls}
    </header>
    {response?.stale && <p role="status" className="text-sm text-theme-secondary">{weather.stale}</p>}
    <div className="flex flex-wrap items-center gap-2">
      <Button type="button" size="sm" variant={button(body === "sun")} aria-pressed={body === "sun"}
        onClick={() => setBody("sun")}><Sun aria-hidden />{copy.sun}</Button>
      <Button type="button" size="sm" variant={button(body === "moon")} aria-pressed={body === "moon"}
        onClick={() => setBody("moon")}><Moon aria-hidden />{copy.moon}</Button>
      {(["twilight", "magic"] as const).map(item =>
        <Button type="button" key={item} size="sm" variant={button(mode === item)}
          aria-pressed={mode === item} onClick={() => setMode(item)}>{copy[item]}</Button>)}
    </div>
    <div className="astro-timeline">
      <div className="mb-1 flex justify-between gap-2 text-xs tabular-nums text-theme-secondary">
        <span>{copy.day} {duration(data.daylight_minutes)}</span><span>{copy.night} {duration(data.night_minutes)}</span>
      </div>
      <div aria-hidden className="relative h-6 overflow-hidden rounded-lg ring-1 ring-inset ring-white/15">
        {data.bands[mode].map(band =>
          <span key={band.start} className={"absolute inset-y-0 " + colors[band.kind]}
            style={{ left: percent(band.start) + "%", width: percent(band.end) - percent(band.start) + "%" }} />)}
        <span className="astro-pin absolute inset-y-0 w-0.5 bg-white" style={{ left: percent(selectedAt) + "%" }} />
      </div>
      <div className="astro-scrubber mt-2 flex items-center gap-3 text-sm text-theme-primary">
        <input type="range" min={0} max={max} value={index}
          aria-label={copy.time} aria-valuetext={sliderClock.format(selectedAt)}
          className="h-10 min-w-0 flex-1 accent-teal-500"
          onChange={e => select({ day, index: Number(e.currentTarget.value) })} />
        <output className="min-w-[4ch] text-right font-semibold tabular-nums">{sliderClock.format(selectedAt)}</output>
      </div>
    </div>
    <div className="astro-readouts space-y-4">
      <table className="astro-crossings w-full text-left text-xs sm:text-sm">
        <thead className="text-theme-secondary"><tr>
          <th scope="col" className="sr-only">{copy[mode]}</th>
          <th scope="col" className="text-right font-medium">{copy.morning}</th>
          <th scope="col" className="text-right font-medium">{copy.evening}</th>
        </tr></thead>
        <tbody>{eventRows.map(([name, morning, evening]) => <tr key={name} className="border-b border-theme">
          <th scope="row" className="py-2 font-medium text-theme-secondary">{name}</th>
          <td className="py-2 text-right tabular-nums text-theme-primary">{morning}</td>
          <td className="py-2 text-right tabular-nums text-theme-primary">{evening}</td>
        </tr>)}</tbody>
      </table>
      <div className="astro-body flex flex-wrap items-center gap-4">
        <div className="grid w-full shrink-0 justify-items-center gap-2 text-center sm:w-auto">
          {body === "moon" ? <>
            <MoonDisc illumination={illumination} sunAltitude={sunAltitude} sunAzimuth={sunAzimuth}
              moonAltitude={moonAltitude} moonAzimuth={moonAzimuth} />
            <div>
              <div className="font-semibold tabular-nums text-theme-primary">{number(illumination, 1)}%</div>
              <div className="text-xs text-theme-secondary">{copy.light} · {weather.phases[Math.round(phase / 45) % 8]}</div>
              <div className="mt-1 text-xs text-theme-secondary">
                <a className="underline decoration-dotted underline-offset-2" href={moonSurface.source}
                  title={moonSurface.credit} target="_blank" rel="noreferrer">{copy.moonMap}</a>
                <div>{copy.moonLighting}</div>
              </div>
            </div>
          </> : <>
            <div aria-hidden className="size-24 rounded-full bg-cover sm:size-28"
              style={{ backgroundImage: "url(" + sunSurface.image + ")" }} />
            <div>
              <div className="text-sm font-semibold text-theme-primary">{copy.sunImage}</div>
              <a className="text-xs text-theme-secondary underline decoration-dotted underline-offset-2"
                href={sunSurface.source} title={sunSurface.credit} target="_blank" rel="noreferrer">NASA SDO · AIA 170 nm</a>
            </div>
          </>}
        </div>
        <dl className="grid min-w-0 flex-1 basis-44 grid-cols-2 gap-3 sm:grid-cols-3">
          {details.map(([title, value]) => <div key={title}>
            <dt className="text-xs text-theme-secondary">{title}</dt>
            <dd className="text-sm font-semibold tabular-nums text-theme-primary">{value}</dd>
          </div>)}
        </dl>
      </div>
    </div>
    {upcoming.length > 0 && <div className="border-t border-theme pt-3">
      <h4 className="mb-2 text-sm font-medium text-theme-primary">{copy.future}</h4>
      <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {upcoming.map(event =>
          <li key={event.time} className="text-xs text-theme-secondary">
            {body === "moon" ? weather.phases[event.code * 2] : copy.seasons[event.code]}
            <time className="block font-medium tabular-nums text-theme-primary" dateTime={new Date(event.time).toISOString()}>
              {calendar.format(event.time)}
            </time>
          </li>)}
      </ul>
    </div>}
  </section>;
}
