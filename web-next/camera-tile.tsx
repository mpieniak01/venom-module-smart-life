"use client";

import { Camera } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";

export function CameraTile({ name, subtitle, actions, children }: {
  name: string;
  subtitle: string;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <article aria-label={name} className="glass-panel grid min-w-0 content-start gap-3 self-start rounded-2xl p-3 sm:p-5">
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
  return (
    <div className="flex min-w-0 flex-1 flex-wrap items-end gap-3">
      <label className="min-w-0 flex-1 space-y-1 text-sm text-theme-secondary">
        <span className="flex items-center justify-between gap-2">
          {label}<span className="tabular-nums text-theme-primary">{new Intl.NumberFormat(language).format(zoom)}×</span>
        </span>
        <input type="range" min={1} max={6} step={0.5} value={zoom}
          className="block w-full accent-violet-500" onChange={event => setZoom(Number(event.currentTarget.value))} />
      </label>
      <Button type="button" size="sm" variant="outline" disabled={zoom === 1} onClick={() => setZoom(1)}>
        {resetLabel}
      </Button>
    </div>
  );
}
