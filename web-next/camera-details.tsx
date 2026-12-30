"use client";

import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, LoaderCircle, Maximize2, Minimize2, Play, RefreshCw, Scan, Square } from "lucide-react";
import Image from "next/image";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { VisionOverlay } from "@/lib/optional-modules/vision";

import { useCameraFollow } from "./camera-follow";
import { CameraTile, CameraZoom, VisionCameraLink } from "./camera-tile";
import { api } from "./devices";
import type { WifiCameraState } from "./camera-source";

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

const directions = {
  up: [ArrowUp, "col-start-2 row-start-1"],
  left: [ArrowLeft, "col-start-1 row-start-2"],
  right: [ArrowRight, "col-start-3 row-start-2"],
  down: [ArrowDown, "col-start-2 row-start-3"],
} as const;
type Direction = keyof typeof directions;

const copy = {
  pl: {
    unknown: "Stan nieznany", stale: "Stan nieaktualny", starting: "Uruchamianie", expired: "Brak aktualnego obrazu", connected: "Dostępna", unavailable: "Niedostępna", enabled: "Włączona", disabled: "Wyłączona", liveState: "Na żywo", noImage: "Brak obrazu",
    live: "Podgląd na żywo", stopLive: "Zatrzymaj podgląd", liveError: "Brak obrazu z kamery. Sprawdź połączenie z kamerą w sieci lokalnej.",
    move: "Obrót kamery", left: "W lewo", up: "W górę", down: "W dół", right: "W prawo",
    moveError: "Nie udało się wysłać polecenia obrotu kamery.",
    title: "Obraz i analiza", waiting: "Oczekiwanie na wykrycie osoby w strefie", camera_off: "Kamera jest wyłączona",
    ha_unavailable: "Zdarzenia kamery są niedostępne", capturing: "Pobieranie klatki…", analyzing: "Gemma analizuje obraz…",
    stream_error: "Nie udało się pobrać obrazu", model_error: "Gemma nie zwróciła wyniku",
    analysisLoading: "Pobieranie wyniku…", loading: "Sprawdzanie podglądu…", expand: "Powiększ obraz", collapse: "Wróć do szczegółów",
    retry: "Sprawdź ponownie",
    image: "Klatka przekazana do analizy", result: "Wynik analizy", readable: "Obraz czytelny",
    dark: "Obraz zbyt ciemny", uncertain: "Czytelność niepewna", model: "Model", event: "Zdarzenie",
    keyArea: "Osoba w strefie", eventTime: "Czas zdarzenia", frameTime: "Czas klatki",
    capture: "Do klatki", total: "Do wyniku",
    zoom: "Zoom cyfrowy", resetZoom: "Resetuj zoom",
  },
  en: {
    unknown: "Unknown status", stale: "Stale status", starting: "Starting", expired: "No current video", connected: "Available", unavailable: "Unavailable", enabled: "Enabled", disabled: "Disabled", liveState: "Live", noImage: "No video",
    live: "Live preview", stopLive: "Stop preview", liveError: "No video received. Check the local network connection to the camera.",
    move: "Move camera", left: "Left", up: "Up", down: "Down", right: "Right",
    moveError: "Could not send the camera movement command.",
    title: "Image and analysis", waiting: "Waiting for a person in the monitored area", camera_off: "Camera is off",
    ha_unavailable: "Camera events are unavailable", capturing: "Capturing a frame…", analyzing: "Gemma is analyzing the image…",
    stream_error: "Could not capture an image", model_error: "Gemma did not return a result",
    analysisLoading: "Loading analysis…", loading: "Checking camera preview…", expand: "Enlarge image", collapse: "Back to details",
    retry: "Check again",
    image: "Frame sent for analysis", result: "Analysis result", readable: "Readable image",
    dark: "Image too dark", uncertain: "Uncertain readability", model: "Model", event: "Event",
    keyArea: "Person in monitored area", eventTime: "Event time", frameTime: "Frame time",
    capture: "Time to frame", total: "Time to result",
    zoom: "Digital zoom", resetZoom: "Reset zoom",
  },
  de: {
    unknown: "Zustand unbekannt", stale: "Veralteter Status", starting: "Wird gestartet", expired: "Kein aktuelles Bild", connected: "Verfügbar", unavailable: "Nicht verfügbar", enabled: "Aktiviert", disabled: "Deaktiviert", liveState: "Live", noImage: "Kein Bild",
    live: "Live-Vorschau", stopLive: "Vorschau beenden", liveError: "Kein Bild empfangen. Lokale Netzwerkverbindung zur Kamera prüfen.",
    move: "Kamera bewegen", left: "Nach links", up: "Nach oben", down: "Nach unten", right: "Nach rechts",
    moveError: "Der Bewegungsbefehl konnte nicht gesendet werden.",
    title: "Bild und Analyse", waiting: "Warten auf eine Person im überwachten Bereich", camera_off: "Kamera ist ausgeschaltet",
    ha_unavailable: "Kameraereignisse sind nicht verfügbar", capturing: "Einzelbild wird erfasst…", analyzing: "Gemma analysiert das Bild…",
    stream_error: "Bild konnte nicht erfasst werden", model_error: "Gemma hat kein Ergebnis geliefert",
    analysisLoading: "Analyse wird geladen…", loading: "Kameravorschau wird geprüft…", expand: "Bild vergrößern", collapse: "Zurück zu den Details",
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

type Preview = "off" | "on" | "failed";
export type PreviewControl = { preview: Preview; setPreview: (value: Preview) => void; source?: WifiCameraState; waiting?: boolean };

function PreviewButton({ preview, label, disabled, onClick }: {
  preview: Preview; label: (typeof copy)[keyof typeof copy]; disabled?: boolean; onClick: () => void;
}) {
  const Icon = preview === "on" ? Square : preview === "failed" ? RefreshCw : Play;
  return <Button type="button" size="sm" variant={preview === "on" ? "outline" : "secondary"}
    disabled={disabled} onClick={onClick} className="min-h-10 w-full justify-center rounded-xl">
    <Icon aria-hidden className="size-4" fill={preview === "failed" ? "none" : "currentColor"} />
    {preview === "on" ? label.stopLive : preview === "failed" ? label.retry : label.live}
  </Button>;
}

export function SmartHomeCameraTile({
  name, status, entityId, language, available, source, waiting, detailsOpen, power, details, openExpanded,
}: {
  name: string; status: string; entityId: string; language: string; available: boolean;
  source?: WifiCameraState; waiting?: boolean;
  detailsOpen: boolean; power: ReactNode; details: (control: PreviewControl) => ReactNode; openExpanded: () => void;
}) {
  const label = copy[language as keyof typeof copy] ?? copy.pl;
  const enabled = source?.managed ? source.enabled === true : source?.enabled ?? available;
  const canShow = enabled;
  const [preview, setPreview] = useState<Preview>(canShow ? "on" : "off");
  const failPreview = useCallback(() => setPreview("failed"), []);
  useEffect(() => { setPreview(canShow ? "on" : "off"); }, [canShow]);
  useEffect(() => {
    if (source?.streaming) setPreview(current => current === "failed" ? "on" : current);
  }, [source?.streaming]);
  useEffect(() => {
    if (!source?.managed || !source.streaming || preview !== "failed") return;
    const retry = window.setTimeout(() => setPreview("on"), 3000);
    return () => window.clearTimeout(retry);
  }, [source?.managed, source?.streaming, preview]);
  const control = { preview, setPreview, source, waiting };
  const imageStatus = source?.reason === "status_stale" ? label.stale : source?.streaming && enabled ? label.liveState : enabled ?
    source?.reason === "starting" ? label.starting : source?.reason === "frame_expired" ? label.expired : label.noImage : null;
  const subtitle = source ? [source.available === true ? label.connected : source.available === false ? label.unavailable : label.unknown,
    source.enabled === true ? label.enabled : source.enabled === false ? label.disabled : source.managed ? null : status, imageStatus].filter(Boolean).join(" · ") : status;

  return <CameraTile name={name} subtitle={subtitle} actions={<>
    <VisionCameraLink language={language} />
    {power}
    {details(control)}
  </>}>
    {canShow && !detailsOpen && <>
      <PreviewButton preview={preview} label={label}
        onClick={() => setPreview(preview === "on" ? "off" : "on")} />
      {preview === "on" && <CameraDetails entityId={entityId} language={language} canLive cameraOn inline control={control}
        onInlineError={failPreview} expanded={false} setExpanded={openExpanded} />}
      {preview === "failed" && <p className="text-sm text-theme-secondary" role="status">{label.liveError}</p>}
    </>}
  </CameraTile>;
}

export function CameraDetails({
  entityId, language, expanded, setExpanded, canLive, cameraOn, control, inline = false, onInlineError, testOnly = false,
}: {
  entityId: string; language: string; expanded: boolean; setExpanded: (expanded: boolean) => void;
  canLive?: boolean; cameraOn: boolean; control?: PreviewControl; inline?: boolean; onInlineError?: () => void; testOnly?: boolean;
}) {
  const [failedFrame, setFailedFrame] = useState<string>();
  const [zoom, setZoom] = useState(1);
  const live = inline || control?.preview === "on";
  const previewError = control?.preview === "failed";
  const setPreview = control?.setPreview;
  const [frameReady, setFrameReady] = useState(false);
  const [visible, setVisible] = useState(true);
  const [movement, setMovement] = useState<"sending" | "error">();
  const moving = useRef<AbortController | null>(null);
  const imageButton = useRef<HTMLButtonElement>(null);
  const previousExpanded = useRef(expanded);
  const { analysis, endpoint } = useCameraAnalysis(entityId, !inline);
  const follow = useCameraFollow(endpoint, language);
  const managed = control?.source?.managed === true;
  const liveUrl = endpoint + "/live" + (managed ? "?existing_only=true" : "");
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
      if (!shown) setFrameReady(false);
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
    follow.stop();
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

  const powered = managed ? control?.source?.enabled === true : cameraOn;
  const liveRequested = Boolean(canLive && powered && live);
  const awaitingProvider = control?.waiting || (managed && !control?.source?.streaming);
  const showLive = liveRequested && visible && !previewError && !awaitingProvider;
  const failLive = useCallback(() => {
    if (onInlineError) onInlineError();
    else setPreview?.("failed");
  }, [onInlineError, setPreview]);

  useEffect(() => {
    if (!showLive) {
      setFrameReady(false);
      return;
    }
    if (frameReady) return;
    // MJPEG can have decoded frames before the browser fires a load event.
    const timer = window.setInterval(() => {
      const image = imageButton.current?.querySelector("img");
      if (image?.naturalWidth && image.naturalHeight) setFrameReady(true);
    }, 100);
    const deadline = window.setTimeout(failLive, 18000);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(deadline);
    };
  }, [failLive, frameReady, showLive]);

  if (analysis === "disabled" && !canLive) return null;
  const data = typeof analysis === "object" ? analysis : undefined;
  const capturedAt = powered && (!managed || control?.source?.streaming) && data?.captured_at !== failedFrame ? data?.captured_at : null;
  const image = showLive ? liveUrl : capturedAt ? frameUrl(endpoint, capturedAt) : null;
  const message = analysis === "error" ? label.ha_unavailable : !data ? label.analysisLoading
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

  return <section className="space-y-2" aria-label={label.title}>
    {!inline && !expanded && <h3 className="text-sm font-medium text-theme-primary">{label.title}</h3>}
    {canLive && !inline && <PreviewButton label={label} disabled={!cameraOn}
      preview={control?.preview ?? "off"} onClick={() => setPreview?.(liveRequested ? "off" : "on")} />}
    {liveRequested && awaitingProvider && <p role="status" className="text-sm text-theme-secondary">{control?.waiting ? label.loading : label.noImage}</p>}
    {cameraOn && previewError && <p role="status" className="text-sm text-theme-secondary">{label.liveError}</p>}
    {image && (
      <div className="relative mx-auto aspect-video w-full max-w-[max(10rem,calc((85dvh_-_8rem)*16/9))] overflow-hidden rounded-xl border border-theme bg-black">
        <button ref={imageButton} type="button" aria-expanded={expanded}
          disabled={testOnly || (inline && !frameReady)}
          aria-label={expanded ? label.collapse : label.expand}
          onClick={() => setExpanded(!expanded)}
          className="relative block size-full">
          <Image key={image} src={image} ref={showLive ? attachLiveImage : undefined}
            aria-hidden={inline && !frameReady}
            loading={showLive ? "eager" : undefined}
            alt={showLive ? label.live : label.image} fill unoptimized className="object-contain"
            style={{ transform: "scale(" + zoom + ")" }}
            onError={() => showLive ? failLive() : setFailedFrame(capturedAt ?? undefined)} />
          {showLive && !frameReady && <span role="status"
            className="absolute inset-0 flex items-center justify-center gap-2 bg-slate-950 text-sm text-slate-200">
            <LoaderCircle aria-hidden className="size-5 text-violet-400 motion-safe:animate-spin" />
            {label.loading}
          </span>}
          {!expanded && !testOnly && (!showLive || frameReady) && <span className="absolute bottom-2 right-2 grid size-9 place-items-center rounded-lg border border-white/20 bg-black/65 text-white backdrop-blur-sm">
            <Maximize2 aria-hidden className="size-4" />
          </span>}
        </button>
        <VisionOverlay active={showLive && frameReady && !testOnly} source="xiaomi"
          deviceId={entityId}
          getFrame={() => imageButton.current?.querySelector("img") ?? null}
          style={{ transform: "scale(" + zoom + ")" }}
          onResult={follow.onResult} onEnabledChange={enabled => { if (!enabled) follow.stop(); }} />
      </div>
    )}
    {showLive && frameReady && !testOnly && follow.controls}
    {(inline ? showLive && frameReady : image || canLive) && <div
      className="mx-auto flex w-full max-w-md flex-wrap items-center justify-center gap-3">
      {canLive && !testOnly && <div role="group" aria-label={label.move}
        className="grid size-[120px] shrink-0 grid-cols-3 grid-rows-3 rounded-full bg-theme-overlay ring-1 ring-inset ring-white/10">
        <span className="col-start-2 row-start-2 m-1 grid place-items-center rounded-full bg-violet-500/15 text-violet-400">
          <Scan aria-hidden className="size-5" />
        </span>
        {(Object.keys(directions) as Direction[]).map(direction => {
          const [Arrow, position] = directions[direction];
          return <Button key={direction} icon variant="ghost"
            className={position + " size-10 !p-0 hover:bg-violet-500/20 active:scale-90"}
            aria-label={label[direction]} title={label[direction]}
            disabled={!cameraOn || movement === "sending"} onClick={() => void move(direction)}>
            <Arrow aria-hidden className="size-[22px]" />
          </Button>;
        })}
      </div>}
      {image && <CameraZoom language={language} label={label.zoom} resetLabel={label.resetZoom} zoom={zoom} setZoom={setZoom} />}
    </div>}
    {movement === "error" && <p role="status" className="text-sm text-theme-secondary">{label.moveError}</p>}
    {!inline && analysis !== "disabled" && <div className="rounded-xl border border-theme bg-theme-overlay px-3 py-2 text-sm" role="status">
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
