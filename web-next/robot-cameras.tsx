"use client";

import { useEffect, useRef, useState } from "react";
import { CameraTile, ProviderPreview, VisionCameraLink } from "./camera-tile";
import { RobotCameraControls, useRobotControls, type RobotControl, type RobotController } from "./robot-camera-control";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) throw Object.assign(Error("status"), { status: response.status });
  return response.json();
}
export function useRobotCameras(enabled: boolean, revision: number) {
  return useRobotControls(request, enabled, revision);
}

const copy = {
  pl: ["Dostępna", "Niedostępna", "Stan nieznany", "Włączona", "Wyłączona", "Na żywo", "Oczekiwanie na obraz", "Dostęp do kamery dozwolony", "Dostęp do kamery wyłączony"],
  en: ["Available", "Unavailable", "Unknown status", "Enabled", "Disabled", "Live", "Waiting for video", "Camera access allowed", "Camera access disabled"],
  de: ["Verfügbar", "Nicht verfügbar", "Zustand unbekannt", "Aktiviert", "Deaktiviert", "Live", "Warte auf Bild", "Kamerazugriff erlaubt", "Kamerazugriff deaktiviert"],
};

function RiderPreview({ language }: { language: keyof typeof copy }) {
  const image = useRef<HTMLImageElement>(null);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let url: string | null = null;
    let lastImage = 0;
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      try {
        if (document.visibilityState === "hidden") return;
        const response = await fetch("/api/v1/rider/camera/vision-preview", { cache: "no-store",
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(3500)]) });
        if (!response.ok || response.headers.get("X-Rider-Stale") === "true" || !/^image\/(jpeg|png|webp)$/.test(response.headers.get("Content-Type") ?? "")) throw Error("frame");
        const blob = await response.blob();
        if (controller.signal.aborted || !image.current) return;
        const next = URL.createObjectURL(blob);
        image.current.src = next;
        if (url) URL.revokeObjectURL(url);
        url = next;
        lastImage = performance.now();
      } catch {
        if (!controller.signal.aborted && performance.now() - lastImage > 2500) {
          image.current?.removeAttribute("src");
          setReady(false);
        }
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(() => void read(), 650);
      }
    }
    void read();
    return () => { controller.abort(); clearTimeout(timer); if (url) URL.revokeObjectURL(url); };
  }, []);
  return <div className="relative aspect-video overflow-hidden rounded-xl border border-theme bg-black">
    {/* eslint-disable-next-line @next/next/no-img-element -- same-origin passive bounded snapshots */}
    <img ref={image} alt="Rider-Pi" style={{ visibility: ready ? "visible" : "hidden" }}
      className="size-full object-contain" onLoad={() => setReady(true)} onError={() => setReady(false)} />
    {!ready && <p role="status" className="absolute inset-0 grid place-items-center text-sm text-theme-secondary">{copy[language][6]}</p>}
  </div>;
}

export function robotCameraStatus(state: RobotControl, language: keyof typeof copy) {
  const t = copy[language];
  return [state.available === true ? t[0] : state.available === false ? t[1] : t[2],
    state.enabled === true ? t[state.source === "loona" ? 7 : 3] : state.enabled === false ? t[state.source === "loona" ? 8 : 4] : null, state.streaming ? t[5] : null].filter(Boolean).join(" · ");
}

export function RobotCameras({ controller, language }: { controller: RobotController; language: keyof typeof copy }) {
  return <>{Object.values(controller.states).map(state => {
    // A disconnected device with no recorded state does not create an empty tile.
    if (state.available === false && !state.controllable) return null;
    const name = state.source === "rider" ? "Rider-Pi" : "Loona";
    const subtitle = robotCameraStatus(state, language);
    return <CameraTile key={state.source} name={name} subtitle={subtitle} actions={<VisionCameraLink language={language} />}>
      {state.source === "rider" && state.enabled === true && <RiderPreview language={language} />}
      {state.source === "loona" && state.media_id && /^[a-f0-9-]{36}$/.test(state.media_id) &&
        <ProviderPreview streaming={state.streaming && state.enabled === true} url={"/api/loona/v1/media/" + encodeURIComponent(state.media_id) + "/stream.mjpg"} label={name} language={language} />}
      <RobotCameraControls state={state} command={controller.command} language={language} />
    </CameraTile>;
  })}</>;
}
