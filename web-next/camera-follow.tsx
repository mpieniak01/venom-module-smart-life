"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { visionObjectName, type VisionObject, type VisionResult } from "@/lib/optional-modules/vision";

const copy = {
  pl: {
    confirming: "Potwierdzam kierunek",
    centered: "Obiekt w centrum",
    settling: "Stabilizacja obrazu",
    uncertain: "Słabe wykrycie. Obrót wstrzymany.",
    limit: "Limit kroków osiągnięty. Wybierz cel ponownie.",
    steps: "Kroki",
    threshold: "Wybierz obiekt z wynikiem od 60%.",
    follow: "Obracaj kamerę za obiektem", choose: "Wybierz obiekt", stop: "STOP · śledzenie",
    lost: "Śledzenie zatrzymane. Brak aktualnej pozycji obiektu.",
    error: "Śledzenie zatrzymane. Sprawdź podgląd, patrol i śledzenie w kamerze.",
  },
  en: {
    confirming: "Confirming direction",
    centered: "Target centered",
    settling: "Camera settling",
    uncertain: "Weak detection. Rotation paused.",
    limit: "Step limit reached. Select a target again.",
    steps: "Steps",
    threshold: "Select a target scoring at least 60%.",
    follow: "Turn camera to follow object", choose: "Choose an object", stop: "STOP tracking",
    lost: "Tracking stopped. No current object position.",
    error: "Tracking stopped. Check the preview, patrol and on-camera tracking.",
  },
  de: {
    confirming: "Richtung wird geprüft",
    centered: "Ziel in der Mitte",
    settling: "Kamera stabilisiert sich",
    uncertain: "Schwache Erkennung. Drehung pausiert.",
    limit: "Schrittlimit erreicht. Ziel erneut wählen.",
    steps: "Schritte",
    threshold: "Ziel mit mindestens 60 % auswählen.",
    follow: "Kamera dem Objekt nachführen", choose: "Objekt auswählen", stop: "Verfolgung STOPP",
    lost: "Verfolgung gestoppt. Keine aktuelle Objektposition.",
    error: "Verfolgung gestoppt. Vorschau, Patrouille und Kameraverfolgung prüfen.",
  },
};

type Target = {
  id: number;
  label: string;
  session: string;
  profile: string;
  token?: string;
  busy: boolean;
  pending?: Promise<void>;
  after: number;
};

type Feedback = "lost" | "error" | "limit";
type Progress = { state: "confirming" | "centered" | "settling" | "uncertain"; steps: number; limit: number };
const minScore = 0.6;
const headers = { "Content-Type": "application/json" };

function release(url: string, token: string) {
  // The camera only accepts individual steps. No recurring commands run on the server.
  return fetch(url, {
    method: "POST", headers, keepalive: true, signal: AbortSignal.timeout(1500),
    body: JSON.stringify({ stop: token }),
  }).catch(() => undefined);
}

function current(frame: VisionResult | null): frame is VisionResult {
  return !!frame && frame.source_id === "xiaomi" && frame.origin === "upload"
    && (frame.profile === "hog" || frame.profile === "segformer")
    && performance.now() - frame.captured_ms < 1200
    && document.visibilityState !== "hidden";
}

export function useCameraFollow(endpoint: string, language: string) {
  const url = endpoint + "/follow";
  const label = copy[language as keyof typeof copy] ?? copy.en;
  const target = useRef<Target | null>(null);
  const [frame, setFrame] = useState<VisionResult | null>(null);
  const [selected, setSelected] = useState<number>();
  const releasingRef = useRef(false);
  const [releasing, setReleasing] = useState(false);
  const [progress, setProgress] = useState<Progress>();
  const [message, setMessage] = useState<Feedback>();

  const stop = useCallback((reason?: Feedback) => {
    const active = target.current;
    target.current = null;
    if (active) {
      releasingRef.current = true;
      setReleasing(true);
      const token = active.token;
      const firstRelease = token ? release(url, token) : Promise.resolve();
      void Promise.allSettled([firstRelease, active.pending]).then(async () => {
        if (!token && active.token) await release(url, active.token);
      }).finally(() => {
        releasingRef.current = false;
        setReleasing(false);
      });
    }
    setSelected(undefined);
    setProgress(undefined);
    setMessage(reason);
  }, [url]);

  useEffect(() => {
    const pause = () => {
      stop();
      setFrame(null);
    };
    const visibility = () => {
      if (document.visibilityState === "hidden") pause();
    };
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("pagehide", pause);
    return () => {
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("pagehide", pause);
      pause();
    };
  }, [stop]);

  async function submit(active: Target, result: VisionResult, object: VisionObject) {
    active.busy = true;
    const { source_id, session_id, profile, origin, sequence, captured_ms } = result;
    const { track_id, center_offset } = object;
    try {
      const response = await fetch(url, {
        method: "POST", headers, signal: AbortSignal.timeout(1500),
        body: JSON.stringify({
          token: active.token, source_id, session_id, profile, origin,
          sequence, captured_ms, track_id, center_offset, label: object.label, score: object.score,
        }),
      });
      if (!response.ok) throw new Error("Follow denied");
      const data = await response.json();
      if (!data.token) throw new Error("Missing follow token");
      active.token = data.token;
      if (active !== target.current) return;
      if (data.state === "limit") {
        stop("limit");
        return;
      }
      if (["confirming", "centered", "settling", "uncertain"].includes(data.state)) {
        setProgress({ state: data.state, steps: data.steps, limit: data.limit });
      }
      active.after = data.direction ? performance.now() : captured_ms;
    } catch {
      if (target.current === active) stop("error");
    } finally {
      active.busy = false;
    }
  }

  function queue(active: Target, result: VisionResult, object: VisionObject) {
    if (active.busy || result.captured_ms <= active.after) return;
    active.pending = submit(active, result, object);
  }

  function onResult(result: VisionResult | null) {
    const valid = current(result) ? result : null;
    setFrame(valid);
    const active = target.current;
    if (!active) return;
    const matches = valid?.objects.filter(item => item.track_id === active.id);
    const object = matches?.length === 1 ? matches[0] : null;
    if (!valid || !object || valid.session_id !== active.session || valid.profile !== active.profile
      || object.label !== active.label || !["static", "moving"].includes(object.motion)) {
      stop("lost");
      return;
    }
    queue(active, valid, object);
  }

  function select(id: number) {
    const object = frame?.objects.find(item => item.track_id === id);
    if (target.current || releasingRef.current || !current(frame) || !object || object.score < minScore) return;
    const active = {
      id, label: object.label, session: frame.session_id, profile: frame.profile, busy: false, after: -1,
    };
    target.current = active;
    setSelected(id);
    setMessage(undefined);
    queue(active, frame, object);
  }

  const controls = (selected || (frame?.objects.length ?? 0) > 0 || message) ? (
    <div className="grid gap-2 rounded-xl border border-theme bg-theme-overlay p-2 text-sm text-theme-secondary">
      {selected ? <>
        {progress && <p role="status">
          {label[progress.state]} · {label.steps} {progress.steps}/{progress.limit}
        </p>}
        <Button type="button" variant="outline" onClick={() => stop()}>
        {label.stop} #{selected}
      </Button></> : frame && frame.objects.length > 0 && (
        <label className="grid min-w-0 gap-1">
          {label.follow}
          <select className="min-h-10 w-full rounded-md border border-theme bg-theme-surface px-2 text-theme-primary"
            value="" disabled={releasing} onChange={event => select(Number(event.currentTarget.value))}>
            <option value="" disabled>{label.choose}</option>
            {frame.objects.map(object => <option key={object.track_id} value={object.track_id} disabled={object.score < minScore}>
              #{object.track_id} · {visionObjectName(object)} · {Math.round(object.score * 100)}%
            </option>)}
          </select>
          {frame.objects.some(object => object.score < minScore) && <span>{label.threshold}</span>}
        </label>
      )}
      {message && <p role="status">{label[message]}</p>}
    </div>
  ) : null;
  return { controls, onResult, stop };
}
