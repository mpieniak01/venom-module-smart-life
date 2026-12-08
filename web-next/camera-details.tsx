"use client";

import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Maximize2, Minimize2 } from "lucide-react";
import Image from "next/image";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";

import { CameraTile, CameraZoom } from "./camera-tile";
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

const directions = { left: ArrowLeft, up: ArrowUp, down: ArrowDown, right: ArrowRight };
type Direction = keyof typeof directions;

const copy = {
  pl: {
    live: "Podgląd na żywo", stopLive: "Zatrzymaj podgląd", liveError: "Podgląd na żywo niedostępny.",
    move: "Obrót kamery", left: "W lewo", up: "W górę", down: "W dół", right: "W prawo",
    moveError: "Nie udało się wysłać polecenia obrotu kamery.",
    title: "Obraz i analiza", waiting: "Oczekiwanie na wykrycie osoby w strefie", camera_off: "Kamera jest wyłączona",
    ha_unavailable: "Zdarzenia kamery są niedostępne", capturing: "Pobieranie klatki…", analyzing: "Gemma analizuje obraz…",
    stream_error: "Nie udało się pobrać obrazu", model_error: "Gemma nie zwróciła wyniku",
    loading: "Sprawdzanie podglądu…", expand: "Powiększ obraz", collapse: "Wróć do szczegółów",
    retry: "Sprawdź ponownie",
    image: "Klatka przekazana do analizy", result: "Wynik analizy", readable: "Obraz czytelny",
    dark: "Obraz zbyt ciemny", uncertain: "Czytelność niepewna", model: "Model", event: "Zdarzenie",
    keyArea: "Osoba w strefie", eventTime: "Czas zdarzenia", frameTime: "Czas klatki",
    capture: "Do klatki", total: "Do wyniku",
    zoom: "Zoom cyfrowy", resetZoom: "Resetuj zoom",
  },
  en: {
    live: "Live preview", stopLive: "Stop preview", liveError: "Live preview is unavailable.",
    move: "Move camera", left: "Left", up: "Up", down: "Down", right: "Right",
    moveError: "Could not send the camera movement command.",
    title: "Image and analysis", waiting: "Waiting for a person in the monitored area", camera_off: "Camera is off",
    ha_unavailable: "Camera events are unavailable", capturing: "Capturing a frame…", analyzing: "Gemma is analyzing the image…",
    stream_error: "Could not capture an image", model_error: "Gemma did not return a result",
    loading: "Checking camera preview…", expand: "Enlarge image", collapse: "Back to details",
    retry: "Check again",
    image: "Frame sent for analysis", result: "Analysis result", readable: "Readable image",
    dark: "Image too dark", uncertain: "Uncertain readability", model: "Model", event: "Event",
    keyArea: "Person in monitored area", eventTime: "Event time", frameTime: "Frame time",
    capture: "Time to frame", total: "Time to result",
    zoom: "Digital zoom", resetZoom: "Reset zoom",
  },
  de: {
    live: "Live-Vorschau", stopLive: "Vorschau beenden", liveError: "Live-Vorschau ist nicht verfügbar.",
    move: "Kamera bewegen", left: "Nach links", up: "Nach oben", down: "Nach unten", right: "Nach rechts",
    moveError: "Der Bewegungsbefehl konnte nicht gesendet werden.",
    title: "Bild und Analyse", waiting: "Warten auf eine Person im überwachten Bereich", camera_off: "Kamera ist ausgeschaltet",
    ha_unavailable: "Kameraereignisse sind nicht verfügbar", capturing: "Einzelbild wird erfasst…", analyzing: "Gemma analysiert das Bild…",
    stream_error: "Bild konnte nicht erfasst werden", model_error: "Gemma hat kein Ergebnis geliefert",
    loading: "Kameravorschau wird geprüft…", expand: "Bild vergrößern", collapse: "Zurück zu den Details",
    retry: "Erneut prüfen",
    image: "Zur Analyse gesendetes Bild", result: "Analyseergebnis", readable: "Bild gut erkennbar",
    dark: "Bild zu dunkel", uncertain: "Erkennbarkeit unklar", model: "Modell", event: "Ereignis",
    keyArea: "Person im überwachten Bereich", eventTime: "Ereigniszeit", frameTime: "Aufnahmezeit",
    capture: "Zeit bis zur Aufnahme", total: "Zeit bis zum Ergebnis",
    zoom: "Digitalzoom", resetZoom: "Zoom zurücksetzen",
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

export function SmartHomeCameraTile({
  name, status, entityId, language, available, detailsOpen, details, openExpanded,
}: {
  name: string; status: string; entityId: string; language: string; available: boolean;
  detailsOpen: boolean; details: ReactNode; openExpanded: () => void;
}) {
  const label = copy[language as keyof typeof copy] ?? copy.pl;
  const [preview, setPreview] = useState<"off" | "on" | "failed">("off");
  const failPreview = useCallback(() => setPreview("failed"), []);

  return <CameraTile name={name} subtitle={status} actions={<>
    {available && preview !== "failed" && (
      <Switch checked={preview === "on"} aria-label={name + " · " + label.live}
        onCheckedChange={on => setPreview(on ? "on" : "off")} />
    )}
    {details}
  </>}>
    {available && preview === "on" && !detailsOpen && (
      <CameraDetails entityId={entityId} language={language} canLive cameraOn inline onInlineError={failPreview}
        expanded={false} setExpanded={openExpanded} />
    )}
    {available && preview === "failed" && <div className="flex flex-wrap items-center gap-2">
      <p className="text-sm text-theme-secondary" role="status">{label.liveError}</p>
      <Button type="button" size="sm" variant="outline" onClick={() => setPreview("on")}>{label.retry}</Button>
    </div>}
  </CameraTile>;
}

export function CameraDetails({
  entityId, language, expanded, setExpanded, canLive, cameraOn, initialLive, inline = false, onInlineError, testOnly = false,
}: {
  entityId: string; language: string; expanded: boolean; setExpanded: (expanded: boolean) => void;
  canLive?: boolean; cameraOn: boolean; initialLive?: boolean; inline?: boolean; onInlineError?: () => void; testOnly?: boolean;
}) {
  const [failedFrame, setFailedFrame] = useState<string>();
  const [zoom, setZoom] = useState(1);
  const [live, setLive] = useState(inline || Boolean(initialLive));
  const [previewError, setPreviewError] = useState(false);
  const [inlineReady, setInlineReady] = useState(false);
  const [visible, setVisible] = useState(true);
  const [movement, setMovement] = useState<"sending" | "error">();
  const moving = useRef<AbortController | null>(null);
  const imageButton = useRef<HTMLButtonElement>(null);
  const previousExpanded = useRef(expanded);
  const { analysis, endpoint } = useCameraAnalysis(entityId, !inline);
  const liveUrl = endpoint + "/live";
  const attachLiveImage = useCallback((element: HTMLImageElement | null) => {
    if (!element) return;
    if (element.getAttribute("src") !== liveUrl) element.src = liveUrl;
    // Chromium can keep an MJPEG connection open after the image is detached.
    return () => element.removeAttribute("src");
  }, [liveUrl]);
  const label = copy[language as keyof typeof copy] ?? copy.pl;

  useEffect(() => {
    if (previousExpanded.current !== expanded) {
      previousExpanded.current = expanded;
      imageButton.current?.focus({ preventScroll: expanded });
    }
  }, [expanded]);

  useEffect(() => {
    function updateVisibility() {
      const shown = document.visibilityState !== "hidden";
      if (!shown) setInlineReady(false);
      setVisible(shown);
    }
    updateVisibility();
    document.addEventListener("visibilitychange", updateVisibility);
    return () => {
      document.removeEventListener("visibilitychange", updateVisibility);
      moving.current?.abort();
    };
  }, []);

  async function move(direction: Direction) {
    if (moving.current || !cameraOn) return;
    const controller = new AbortController();
    moving.current = controller;
    setMovement("sending");
    try {
      const response = await fetch(endpoint + "/move", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ direction }),
        signal: controller.signal,
      });
      if (!response.ok) throw new Error("Camera movement failed");
      if (!controller.signal.aborted) setMovement(undefined);
    } catch {
      if (!controller.signal.aborted) setMovement("error");
    } finally {
      moving.current = null;
    }
  }

  const liveRequested = Boolean(canLive && cameraOn && live);
  const showLive = liveRequested && visible && !previewError;
  const failLive = useCallback(() => {
    if (onInlineError) onInlineError();
    else setPreviewError(true);
  }, [onInlineError]);

  useEffect(() => {
    if (!inline || !showLive || inlineReady) return;
    // MJPEG can have decoded frames before the browser fires a load event.
    const timer = window.setInterval(() => {
      const image = imageButton.current?.querySelector("img");
      if (image?.naturalWidth && image.naturalHeight) setInlineReady(true);
    }, 100);
    const deadline = window.setTimeout(failLive, 12000);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(deadline);
    };
  }, [failLive, inline, inlineReady, showLive]);

  if (analysis === "disabled") return null;
  const data = typeof analysis === "object" ? analysis : undefined;
  const capturedAt = cameraOn && data?.captured_at !== failedFrame ? data?.captured_at : null;
  const image = showLive ? liveUrl : capturedAt ? frameUrl(endpoint, capturedAt) : null;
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
    {!inline && !expanded && <h3 className="text-sm font-medium text-theme-primary">{label.title}</h3>}
    {canLive && !inline && <Button type="button" size="sm" variant="outline" disabled={!cameraOn}
      onClick={() => {
        setLive(!liveRequested || previewError);
        setPreviewError(false);
      }}>
      {liveRequested && !previewError ? label.stopLive : label.live}
    </Button>}
    {inline && showLive && !inlineReady && <p role="status" className="text-sm text-theme-secondary">{label.loading}</p>}
    {liveRequested && previewError && <p role="status" className="text-sm text-theme-secondary">{label.liveError}</p>}
    {image && (
      <button ref={imageButton} type="button" aria-expanded={expanded}
        hidden={inline && !inlineReady} disabled={testOnly}
        aria-label={expanded ? label.collapse : label.expand}
        onClick={() => setExpanded(!expanded)}
        className="relative mx-auto block aspect-video w-full max-w-[max(10rem,calc((85dvh_-_8rem)*16/9))] overflow-hidden rounded-xl border border-theme bg-black">
        <Image key={image} src={image} ref={showLive ? attachLiveImage : undefined}
          loading={showLive ? "eager" : undefined}
          alt={showLive ? label.live : label.image} fill unoptimized className="object-contain"
          style={{ transform: "scale(" + zoom + ")" }}
          onError={() => showLive ? failLive() : setFailedFrame(capturedAt ?? undefined)} />
        {!expanded && !testOnly && <span className="absolute bottom-2 right-2 rounded bg-black/75 p-1.5 text-white">
          <Maximize2 aria-hidden className="size-4" />
        </span>}
      </button>
    )}
    {(inline ? showLive && inlineReady : image || canLive) && <div className="flex flex-wrap items-end gap-3">
      {canLive && !testOnly && <div role="group" aria-label={label.move} className="flex flex-wrap gap-1">
        {(Object.keys(directions) as Direction[]).map(direction => {
          const Arrow = directions[direction];
          return <Button key={direction} type="button" size="sm" variant="outline"
            className="size-9 !px-0" aria-label={label[direction]} title={label[direction]}
            disabled={!cameraOn || movement === "sending"} onClick={() => void move(direction)}>
            <Arrow aria-hidden className="size-4" />
          </Button>;
        })}
      </div>}
      {image && <CameraZoom language={language} label={label.zoom} resetLabel={label.resetZoom} zoom={zoom} setZoom={setZoom} />}
    </div>}
    {movement === "error" && <p role="status" className="text-sm text-theme-secondary">{label.moveError}</p>}
    {!inline && <div className="rounded-xl border border-theme bg-theme-overlay px-3 py-2 text-sm" role="status">
      <span className="text-theme-secondary">{label.result} </span>
      <span className="text-theme-primary">{message}</span>
    </div>}
    {expanded && <dl className="rounded-xl border border-theme bg-theme-overlay px-3 text-sm">
      {rows.filter(row => row.value).map(row => <div key={row.name} className="flex items-start justify-between gap-3 border-b border-theme py-2 last:border-b-0">
        <dt className="text-theme-secondary">{row.name}</dt>
        <dd className="text-right text-theme-primary">{row.value}</dd>
      </div>)}
    </dl>}
    {expanded && <Button type="button" size="sm" variant="outline"
      onClick={() => setExpanded(false)}>
      <Minimize2 aria-hidden className="size-4" />{label.collapse}
    </Button>}
  </section>;
}
