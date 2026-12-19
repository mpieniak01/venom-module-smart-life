"use client";

import { Camera, Minus, Plus, RotateCcw } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";

export function CameraTile({ name, subtitle, actions, children }: {
  name: string;
  subtitle: string;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <article aria-label={name} className="glass-panel grid min-w-0 content-start gap-3 self-start rounded-2xl p-3 sm:p-4">
      <header className="flex min-h-11 items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-theme-overlay text-theme-muted">
            <Camera className="size-5" aria-hidden />
          </span>
          <div className="min-w-0">
            <h2 className="truncate font-semibold text-theme-primary" title={name}>{name}</h2>
            <p className="truncate text-xs text-theme-secondary" title={subtitle}>{subtitle}</p>
          </div>
        </div>
        {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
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
