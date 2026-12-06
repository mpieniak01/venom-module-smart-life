"use client";

import { Maximize2, Minimize2 } from "lucide-react";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";

import { api } from "./devices";

type CameraAnalysis = {
  status: string;
  model: string;
  event_type: string | null;
  event_at: string | null;
  captured_at: string | null;
  capture_ms: number | null;
  total_ms: number | null;
  readability: "readable" | "dark" | "uncertain" | null;
};

const copy = {
  pl: {
    title: "Obraz i analiza", waiting: "Oczekiwanie na wykrycie osoby w strefie", camera_off: "Kamera jest wyłączona",
    ha_unavailable: "Zdarzenia kamery są niedostępne", capturing: "Pobieranie klatki…", analyzing: "Gemma analizuje obraz…",
    stream_error: "Nie udało się pobrać obrazu", model_error: "Gemma nie zwróciła wyniku",
    loading: "Sprawdzanie podglądu…", expand: "Powiększ obraz", collapse: "Wróć do szczegółów",
    openDetails: "Otwórz szczegóły kamery", thumbnailHint: "Kliknij miniaturę lub nazwę kamery, aby otworzyć szczegóły.",
    image: "Klatka przekazana do analizy", result: "Wynik analizy", readable: "Obraz czytelny",
    dark: "Obraz zbyt ciemny", uncertain: "Czytelność niepewna", model: "Model", event: "Zdarzenie",
    keyArea: "Osoba w strefie", eventTime: "Czas zdarzenia", frameTime: "Czas klatki",
    capture: "Do klatki", total: "Do wyniku",
  },
  en: {
    title: "Image and analysis", waiting: "Waiting for a person in the monitored area", camera_off: "Camera is off",
    ha_unavailable: "Camera events are unavailable", capturing: "Capturing a frame…", analyzing: "Gemma is analyzing the image…",
    stream_error: "Could not capture an image", model_error: "Gemma did not return a result",
    loading: "Checking camera preview…", expand: "Enlarge image", collapse: "Back to details",
    openDetails: "Open camera details", thumbnailHint: "Select the thumbnail or camera name to open details.",
    image: "Frame sent for analysis", result: "Analysis result", readable: "Readable image",
    dark: "Image too dark", uncertain: "Uncertain readability", model: "Model", event: "Event",
    keyArea: "Person in monitored area", eventTime: "Event time", frameTime: "Frame time",
    capture: "Time to frame", total: "Time to result",
  },
  de: {
    title: "Bild und Analyse", waiting: "Warten auf eine Person im überwachten Bereich", camera_off: "Kamera ist ausgeschaltet",
    ha_unavailable: "Kameraereignisse sind nicht verfügbar", capturing: "Einzelbild wird erfasst…", analyzing: "Gemma analysiert das Bild…",
    stream_error: "Bild konnte nicht erfasst werden", model_error: "Gemma hat kein Ergebnis geliefert",
    loading: "Kameravorschau wird geprüft…", expand: "Bild vergrößern", collapse: "Zurück zu den Details",
    openDetails: "Kameradetails öffnen", thumbnailHint: "Wähle die Miniatur oder den Kameranamen, um die Details zu öffnen.",
    image: "Zur Analyse gesendetes Bild", result: "Analyseergebnis", readable: "Bild gut erkennbar",
    dark: "Bild zu dunkel", uncertain: "Erkennbarkeit unklar", model: "Modell", event: "Ereignis",
    keyArea: "Person im überwachten Bereich", eventTime: "Ereigniszeit", frameTime: "Aufnahmezeit",
    capture: "Zeit bis zur Aufnahme", total: "Zeit bis zum Ergebnis",
  },
} as const;

function useCameraAnalysis(entityId: string, active: boolean) {
  const [analysis, setAnalysis] = useState<CameraAnalysis | "disabled" | "error">();
  const endpoint = api + "/devices/" + encodeURIComponent(entityId) + "/camera-analysis";

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    let fetching = false;
    let enabled = true;
    async function read() {
      if (!enabled || fetching || document.visibilityState === "hidden") return;
      fetching = true;
      try {
        const response = await fetch(endpoint, { signal: controller.signal, cache: "no-store" });
        if (controller.signal.aborted) return;
        if (response.status === 404) {
          enabled = false;
          setAnalysis("disabled");
        } else if (response.ok) {
          const value: CameraAnalysis = await response.json();
          if (!controller.signal.aborted) setAnalysis(value);
        } else {
          setAnalysis("error");
        }
      } catch {
        if (!controller.signal.aborted) setAnalysis("error");
      } finally {
        fetching = false;
      }
    }
    void read();
    const timer = window.setInterval(() => void read(), 2500);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [active, endpoint]);

  return { analysis, endpoint };
}

function frameUrl(endpoint: string, capturedAt: string) {
  return endpoint + "/frame?" + new URLSearchParams({ captured_at: capturedAt });
}

export function CameraThumbnail({ entityId, active, cameraOn, language, onOpen, hint }: {
  entityId: string; active: boolean; cameraOn: boolean; language: string; onOpen: () => void; hint: string;
}) {
  const { analysis, endpoint } = useCameraAnalysis(entityId, active && cameraOn);
  const [failedFrame, setFailedFrame] = useState<string>();
  const label = copy[language as keyof typeof copy] ?? copy.pl;
  const capturedAt = cameraOn && typeof analysis === "object" ? analysis.captured_at : null;
  const thumbnail = capturedAt && capturedAt !== failedFrame;
  return <div className="mt-2 flex items-center gap-3 rounded-lg border border-theme bg-theme-overlay px-2.5 py-2">
    {thumbnail && <button type="button" aria-label={label.openDetails} onClick={onOpen}
      className="relative aspect-video w-28 max-w-[42%] shrink-0 overflow-hidden rounded-md border border-theme bg-black sm:w-32">
      <Image src={frameUrl(endpoint, capturedAt)} alt={label.image} fill unoptimized
        className="object-contain" onError={() => setFailedFrame(capturedAt)} />
    </button>}
    <p className="text-sm text-theme-secondary">{thumbnail ? label.thumbnailHint : hint}</p>
  </div>;
}

export function CameraDetails({ entityId, language, expanded, setExpanded }: {
  entityId: string; language: string; expanded: boolean; setExpanded: (expanded: boolean) => void;
}) {
  const [failedFrame, setFailedFrame] = useState<string>();
  const toggle = useRef<HTMLButtonElement>(null);
  const previousExpanded = useRef(expanded);
  const { analysis, endpoint } = useCameraAnalysis(entityId, true);
  const label = copy[language as keyof typeof copy] ?? copy.pl;

  useEffect(() => {
    if (previousExpanded.current !== expanded) {
      previousExpanded.current = expanded;
      toggle.current?.focus();
    }
  }, [expanded]);

  if (analysis === "disabled") return null;
  const data = typeof analysis === "object" ? analysis : undefined;
  const withFrame = Boolean(data?.captured_at && data.captured_at !== failedFrame);
  const message = analysis === "error" ? label.ha_unavailable : !data ? label.loading
    : data.readability ? label[data.readability] : label[data.status as keyof typeof label] ?? label.waiting;
  const time = new Intl.DateTimeFormat(language, { dateStyle: "short", timeStyle: "medium" });
  const decimal = new Intl.NumberFormat(language, { maximumFractionDigits: 1 });
  const rows = [
    { name: label.model, value: data?.model },
    { name: label.event, value: data?.event_type === "Key Area Human" ? label.keyArea + " (Key Area Human)" : data?.event_type },
    { name: label.eventTime, value: data?.event_at ? time.format(new Date(data.event_at)) : null },
    { name: label.frameTime, value: data?.captured_at ? time.format(new Date(data.captured_at)) : null },
    { name: label.capture, value: data?.capture_ms != null ? decimal.format(data.capture_ms / 1000) + " s" : null },
    { name: label.total, value: data?.total_ms != null ? decimal.format(data.total_ms / 1000) + " s" : null },
  ];

  return <section className="space-y-3" aria-label={label.title}>
    {!expanded && <h3 className="text-sm font-medium text-theme-primary">{label.title}</h3>}
    {withFrame && data?.captured_at && <>
      <button ref={expanded ? undefined : toggle} type="button" aria-expanded={expanded}
        aria-label={expanded ? label.collapse : label.expand}
        onClick={() => setExpanded(!expanded)}
        className="relative block aspect-video w-full overflow-hidden rounded-xl border border-theme bg-black">
        <Image src={frameUrl(endpoint, data.captured_at)}
          alt={label.image} fill unoptimized className="object-contain"
          onError={() => setFailedFrame(data.captured_at ?? undefined)} />
        {!expanded && <span className="absolute bottom-2 right-2 inline-flex items-center gap-1 rounded bg-black/75 px-2 py-1 text-xs text-white">
          <Maximize2 aria-hidden className="size-3" />{label.expand}
        </span>}
      </button>
    </>}
    <div className="rounded-xl border border-theme bg-theme-overlay px-3 py-2 text-sm" role="status">
      <span className="text-theme-secondary">{label.result} </span>
      <span className="text-theme-primary">{message}</span>
    </div>
    {expanded && <dl className="rounded-xl border border-theme bg-theme-overlay px-3 text-sm">
      {rows.filter(row => row.value).map(row => <div key={row.name} className="flex items-start justify-between gap-3 border-b border-theme py-2 last:border-b-0">
        <dt className="text-theme-secondary">{row.name}</dt>
        <dd className="text-right text-theme-primary">{row.value}</dd>
      </div>)}
    </dl>}
    {expanded && <Button ref={toggle} type="button" size="sm" variant="outline"
      onClick={() => setExpanded(false)}>
      <Minimize2 aria-hidden className="size-4" />{label.collapse}
    </Button>}
  </section>;
}
