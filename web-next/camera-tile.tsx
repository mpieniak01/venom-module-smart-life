"use client";

import { Camera, Maximize2, Minus, Plus, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";

export function CameraTile({ name, subtitle, actions, children }: {
  name: string;
  subtitle: string;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <article aria-label={name} className="glass-panel grid min-w-0 grid-cols-1 content-start gap-3 self-start rounded-2xl p-3 sm:p-4">
      <header className="flex min-h-11 flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-[1_1_10rem] items-center gap-2.5">
          <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-theme-overlay text-theme-muted">
            <Camera className="size-5" aria-hidden />
          </span>
          <div className="min-w-0">
            <h2 className="truncate font-semibold text-theme-primary" title={name}>{name}</h2>
            <p className="break-words text-xs text-theme-secondary" title={subtitle}>{subtitle}</p>
          </div>
        </div>
        {actions && <div className="ml-auto flex shrink-0 items-center gap-2">{actions}</div>}
      </header>
      {children}
    </article>
  );
}

export function CameraZoom({ language, label, resetLabel, zoom, setZoom }: {
  language: string;
  label: string;
  resetLabel: string;
  zoom: number;
  setZoom: (zoom: number) => void;
}) {
  const actions = {
    pl: ["Pomniejsz", "Powiększ"],
    en: ["Zoom out", "Zoom in"],
    de: ["Verkleinern", "Vergrößern"],
  }[language] ?? ["Zoom out", "Zoom in"];
  const value = new Intl.NumberFormat(language).format(zoom) + "×";
  return (
    <div role="group" aria-label={label} className="grid min-w-0 flex-[1_1_8rem] grid-rows-[repeat(3,40px)]">
      <div className="flex items-center justify-between gap-1 text-xs font-medium text-theme-secondary">
        <span>{label}</span>
        <span className="shrink-0 rounded-md bg-theme-overlay px-2 py-1 font-semibold tabular-nums text-theme-primary">{value}</span>
      </div>
      <div className="relative flex h-10 items-center">
        <span aria-hidden className="pointer-events-none absolute inset-x-1 h-1.5 overflow-hidden rounded-full bg-violet-400/25">
          <span className="block h-full bg-violet-500" style={{ width: ((zoom - 1) * 20) + "%" }} />
        </span>
        <input type="range" min={1} max={6} step={0.5} value={zoom} aria-label={label} aria-valuetext={value}
          className="relative block h-full w-full min-w-0 cursor-pointer appearance-none !border-0 !bg-transparent !p-0 !shadow-none accent-violet-500
            [&::-webkit-slider-thumb]:size-4 [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:rounded-full
            [&::-webkit-slider-thumb]:bg-violet-500 [&::-webkit-slider-thumb]:ring-2 [&::-webkit-slider-thumb]:ring-violet-300"
          onChange={event => setZoom(Number(event.currentTarget.value))} />
      </div>
      <div className="grid grid-cols-3 gap-1">
        <Button icon variant="outline" aria-label={actions[0]} title={actions[0]} disabled={zoom <= 1}
          className="h-10 rounded-xl !p-0" onClick={() => setZoom(zoom - 0.5)}>
          <Minus aria-hidden className="size-[22px]" />
        </Button>
        <Button icon variant="outline" aria-label={resetLabel} title={resetLabel} disabled={zoom === 1}
          className="h-10 rounded-xl !p-0" onClick={() => setZoom(1)}>
          <RotateCcw aria-hidden className="size-[22px]" />
        </Button>
        <Button icon variant="outline" aria-label={actions[1]} title={actions[1]} disabled={zoom >= 6}
          className="h-10 rounded-xl !p-0" onClick={() => setZoom(zoom + 0.5)}>
          <Plus aria-hidden className="size-[22px]" />
        </Button>
      </div>
    </div>
  );
}

export function VisionCameraLink({ language }: { language: string }) {
  const label = { pl: "Otwórz Vision", en: "Open Vision", de: "Vision öffnen" }[language] ?? "Open Vision";
  return <Link href="/vision" prefetch={false} className="text-xs text-theme-secondary underline underline-offset-4">{label}</Link>;
}

// A viewer consumes the single server-owned MJPEG and never controls capture.
export function ProviderPreview({ streaming, url, label, language, overlay }: {
  streaming: boolean; url: string; label: string; language: string;
  overlay?: (getFrame: () => HTMLImageElement | null, zoom: number) => ReactNode;
}) {
  const [visible, setVisible] = useState(true);
  const [failed, setFailed] = useState(false);
  const [zoom, setZoom] = useState(1);
  const image = useRef<HTMLImageElement | null>(null);
  const container = useRef<HTMLDivElement>(null);
  const labels = {
    pl: ["Zoom cyfrowy", "Resetuj zoom", "Powiększ obraz", "Brak obrazu"],
    en: ["Digital zoom", "Reset zoom", "Enlarge image", "No video"],
    de: ["Digitalzoom", "Zoom zurücksetzen", "Bild vergrößern", "Kein Bild"],
  }[language] ?? ["Digital zoom", "Reset zoom", "Enlarge image", "No video"];
  const attach = useCallback((element: HTMLImageElement | null) => {
    if (!element) return;
    image.current = element;
    element.src = url;
    return () => { image.current = null; element.removeAttribute("src"); };
  }, [url]);
  useEffect(() => {
    function visibility() { setVisible(document.visibilityState !== "hidden"); }
    visibility();
    document.addEventListener("visibilitychange", visibility);
    return () => document.removeEventListener("visibilitychange", visibility);
  }, []);
  useEffect(() => {
    if (!streaming) { setFailed(false); return; }
    if (!failed || !visible) return;
    const timer = window.setTimeout(() => setFailed(false), 3000);
    return () => window.clearTimeout(timer);
  }, [streaming, failed, visible]);
  if (!streaming || !visible) return null;
  if (failed) return <p role="status" className="text-sm text-theme-secondary">{labels[3]}</p>;
  return <>
    <div ref={container} className="relative aspect-video overflow-hidden rounded-xl border border-theme bg-black">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img ref={attach} alt={label} className="size-full object-contain" style={{ transform: `scale(${zoom})` }}
        onError={() => setFailed(true)} />
      {overlay?.(() => image.current, zoom)}
      <Button icon variant="ghost" aria-label={labels[2]} className="absolute bottom-2 right-2 size-9 bg-black/65 text-white"
        onClick={() => { void container.current?.requestFullscreen?.().catch(() => {}); }}>
        <Maximize2 aria-hidden className="size-4" />
      </Button>
    </div>
    <CameraZoom language={language} label={labels[0]} resetLabel={labels[1]} zoom={zoom} setZoom={setZoom} />
  </>;
}
