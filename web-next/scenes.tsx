"use client";

import { ChevronDown, Lightbulb, Play, RefreshCw } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { Button } from "@/components/ui/button";

import { api, type DetailsCopy } from "./devices";

type SceneLight = {
  entity_id: string;
  name: string;
  state: "on" | "off";
  brightness_pct: number | null;
  color_temp_kelvin: number | null;
};

type Scene = {
  id: string;
  name: string;
  available: boolean;
  description?: string | null;
  lights?: SceneLight[];
};

export function Scenes({ copy, offline, refresh }: {
  copy: DetailsCopy; offline: boolean; refresh: () => void;
}) {
  const [items, setItems] = useState<Scene[]>();
  const [loadState, setLoadState] = useState<"loading" | "ready" | "error">("loading");
  const [pending, setPending] = useState<string>();
  const [result, setResult] = useState<{ id: string; message: "actionError" | "accepted" }>();
  const [attempt, setAttempt] = useState(0);
  const [openScene, setOpenScene] = useState<string>();
  const previewPrefix = useId();
  const label = copy.scenes;

  useEffect(() => {
    if (offline) return;
    const controller = new AbortController();
    void fetch(api + "/scenes", { cache: "no-store", signal: controller.signal }).then(async response => {
      if (!response.ok) throw new Error("Scenes request failed");
      const scenes: Scene[] = await response.json();
      if (controller.signal.aborted) return;
      setItems(scenes);
      setLoadState("ready");
    }).catch(() => {
      if (!controller.signal.aborted) setLoadState("error");
    });
    return () => controller.abort();
  }, [offline, attempt]);

  async function activate(scene: Scene) {
    setPending(scene.id);
    setResult(undefined);
    try {
      const response = await fetch(api + "/scenes/" + encodeURIComponent(scene.id) + "/activate", {
        method: "POST",
      });
      if (!response.ok) throw new Error("Scene activation failed");
      setResult({ id: scene.id, message: "accepted" });
      refresh();
    } catch {
      setResult({ id: scene.id, message: "actionError" });
    } finally {
      setPending(undefined);
    }
  }

  return (
    <div className="max-w-3xl space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-theme-secondary">{label.guide}</p>
        <Button type="button" variant="outline" className="min-h-11"
          disabled={offline || loadState === "loading" || Boolean(pending)} onClick={() => {
            setLoadState("loading");
            setAttempt(value => value + 1);
          }}>
          <RefreshCw className="size-4" aria-hidden="true" />
          {label.refresh}
        </Button>
      </div>
      {offline ? <p role="status">{copy.unavailable}</p> :
        loadState === "error" ? <p role="status">{label.loadError}</p> :
        loadState === "loading" ? <p role="status">{label.loading}</p> :
        items?.length === 0 ? <p>{label.empty}</p> : null}
      {!!items?.length && (
        <ul className="space-y-2 sm:space-y-3">
          {items.map(scene => {
            const expanded = openScene === scene.id;
            const previewId = previewPrefix + "-" + scene.id;
            const sending = pending === scene.id;
            return (
              <li key={scene.id} className="min-w-0">
                <div className="grid grid-cols-[2.75rem_minmax(0,1fr)] items-center gap-1">
                  <Button type="button" variant="ghost" icon className="size-11 rounded-lg p-0"
                    aria-label={scene.name + " · " + label.details}
                    aria-expanded={expanded} aria-controls={previewId}
                    onClick={() => setOpenScene(expanded ? undefined : scene.id)}>
                    <ChevronDown className={expanded ? "size-4 rotate-180" : "size-4"} aria-hidden="true" />
                  </Button>
                  <Button type="button" variant="outline"
                    className="h-auto min-h-16 w-full justify-start gap-2.5 whitespace-normal rounded-xl bg-theme-surface px-2.5 py-2 text-start sm:px-3"
                    aria-label={label.activate + " · " + scene.name} aria-busy={sending}
                    disabled={offline || loadState !== "ready" || Boolean(pending) || !scene.available}
                    onClick={() => void activate(scene)}>
                    <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-theme-overlay text-theme-muted">
                      <Play className="size-4" aria-hidden="true" />
                    </span>
                    <span className="min-w-0 [overflow-wrap:anywhere]">
                      <span className="block font-semibold text-theme-primary">{scene.name}</span>
                      <span className="mt-0.5 block text-xs font-normal text-theme-secondary">
                        {sending ? label.sending : scene.available ? label.activate : label.unavailable}
                      </span>
                    </span>
                  </Button>
                </div>
                {result?.id === scene.id && (
                  <p role="status" className="ml-12 mt-1 text-sm text-theme-secondary">{label[result.message]}</p>
                )}
                <div id={previewId} hidden={!expanded}
                  className="ml-12 mt-2 space-y-3 rounded-xl border border-theme p-3 sm:p-4">
                  {scene.description && <p className="break-words text-sm text-theme-secondary">{scene.description}</p>}
                  {scene.lights?.length ? (
                    <ul aria-label={label.effects} className="divide-y divide-[var(--border)]">
                      {scene.lights.map(light => (
                        <li key={light.entity_id} className="flex gap-2 py-2 first:pt-0 last:pb-0">
                          <Lightbulb className="mt-0.5 size-4 shrink-0 text-theme-secondary" aria-hidden="true" />
                          <div className="min-w-0">
                            <p className="break-words text-sm font-medium text-theme-primary">{light.name}</p>
                            <p className="flex flex-wrap gap-x-3 text-sm text-theme-secondary">
                              <span>{label[light.state]}</span>
                              {light.brightness_pct != null && <span>{copy.brightness} {light.brightness_pct}%</span>}
                              {light.color_temp_kelvin != null && <span>{copy.temperature} {light.color_temp_kelvin} K</span>}
                            </p>
                          </div>
                        </li>
                      ))}
                    </ul>
                  ) : !scene.description && <p className="text-sm text-theme-secondary">{label.noPreview}</p>}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
