"use client";

import { useEffect, useRef, useState } from "react";

type Source = "rider" | "loona";
type PrivacyKey = "camera" | "microphone" | "voice_interaction" | "ai_draw";
type Request = <T>(path: string, options?: RequestInit) => Promise<T>;
export type RobotControl = {
  source: Source;
  available: boolean | null;
  enabled: boolean | null;
  streaming: boolean;
  reason: string;
  controllable: boolean;
  session?: string;
  revision?: number;
  reservation_generation?: number;
  controls?: Partial<Record<PrivacyKey, boolean>>;
  media_id?: string | null;
  media_stopping?: boolean;
  frame_age_seconds?: number | null;
};
const paths = { rider: "/api/v1/rider/camera/power", loona: "/api/loona/v1/camera/control" };
const sources = ["rider", "loona"] as const;
const keys = ["camera", "microphone", "voice_interaction", "ai_draw"] as const;

export function parseRobotControl(source: Source, input: unknown): RobotControl | null {
  if (!input || typeof input !== "object") return null;
  const state = input as Partial<RobotControl>;
  if ((typeof state.available !== "boolean" && state.available !== null) ||
    (typeof state.enabled !== "boolean" && state.enabled !== null) ||
    typeof state.controllable !== "boolean" || typeof state.streaming !== "boolean") return null;
  return { ...state, source, available: state.available, enabled: state.enabled, streaming: state.streaming,
    reason: typeof state.reason === "string" ? state.reason : "unknown", controllable: state.controllable };
}

export function useRobotControls(request: Request, enabled: boolean, revision: number) {
  const [states, setStates] = useState<Partial<Record<Source, RobotControl>>>({});
  const mutation = useRef<Partial<Record<Source, boolean>>>({});
  const versions = useRef({ rider: 0, loona: 0 });
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const unsupported = new Set<Source>();
    async function read(source: Source, explicit: boolean) {
      if (mutation.current[source] || unsupported.has(source)) return;
      const version = versions.current[source];
      try {
        const path = paths[source] + (source === "rider" && explicit ? "?refresh=true" : "");
        const data = await request<unknown>(path, { cache: "no-store", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(6000)]) });
        const state = parseRobotControl(source, data);
        if (!state) throw Error("status");
        if (!controller.signal.aborted && version === versions.current[source] && !mutation.current[source]) setStates(previous => ({ ...previous, [source]: state }));
      } catch (error) {
        if (controller.signal.aborted || version !== versions.current[source] || mutation.current[source]) return;
        // Only a confirmed missing endpoint suppresses later reads.
        if (error instanceof Error && "status" in error && error.status === 404) unsupported.add(source);
        setStates(previous => {
          const old = previous[source];
          if (!old) return previous;
          return { ...previous, [source]: { ...old, available: null, enabled: null, streaming: false, controllable: false, reason: "status_stale" } };
        });
      }
    }
    async function tick(explicit = false) {
      if (explicit || document.visibilityState !== "hidden") await Promise.all(sources.map(source => read(source, explicit)));
      if (!controller.signal.aborted) timer = setTimeout(() => void tick(), 5000);
    }
    void tick(true);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [enabled, request, revision]);

  async function command(state: RobotControl, key: PrivacyKey, enabled: boolean) {
    const source = state.source;
    if (mutation.current[source] || !state.controllable) throw Error("command");
    const payload = source === "rider" ? { enabled, session: state.session, revision: state.revision } :
      { key, enabled, reservation_generation: state.reservation_generation };
    mutation.current[source] = true;
    versions.current[source]++;
    try {
      const result = parseRobotControl(source, await request<unknown>(paths[source], {
        method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload), signal: AbortSignal.timeout(25000),
      }));
      if (!result) throw Error("status");
      setStates(previous => ({ ...previous, [source]: result }));
    } finally { mutation.current[source] = false; versions.current[source]++; }
  }
  return { states, command };
}

const labels = {
  pl: { camera: "Kamera", microphone: "Mikrofon", voice_interaction: "Interakcja głosowa", ai_draw: "Rysowanie AI", on: "Włączona", off: "Wyłączona", allow: "Dozwolony dostęp", denied: "Dostęp wyłączony", pending: "Oczekiwanie na potwierdzenie", failed: "Nie potwierdzono zmiany", unknown: "Stan nieznany", preview: "Podgląd uruchom w panelu Loony", disabled: "Sterowanie wymaga aktywnej sesji" },
  en: { camera: "Camera", microphone: "Microphone", voice_interaction: "Voice interaction", ai_draw: "AI drawing", on: "Enabled", off: "Disabled", allow: "Access allowed", denied: "Access disabled", pending: "Waiting for confirmation", failed: "Change not confirmed", unknown: "Unknown status", preview: "Start preview in the Loona panel", disabled: "Control requires an active session" },
  de: { camera: "Kamera", microphone: "Mikrofon", voice_interaction: "Sprachinteraktion", ai_draw: "KI-Zeichnung", on: "Aktiviert", off: "Deaktiviert", allow: "Zugriff erlaubt", denied: "Zugriff deaktiviert", pending: "Warte auf Bestätigung", failed: "Änderung nicht bestätigt", unknown: "Zustand unbekannt", preview: "Vorschau im Loona-Panel starten", disabled: "Steuerung erfordert eine aktive Sitzung" },
};
export type RobotController = ReturnType<typeof useRobotControls>;

export function RobotCameraControls({ state, command, language }: {
  state: RobotControl;
  command: RobotController["command"];
  language: keyof typeof labels;
}) {
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);
  const t = labels[language];
  const options: Partial<Record<PrivacyKey, boolean | null>> = state.source === "rider" ? { camera: state.enabled } : state.controls ?? {};
  const allowed = state.available === true && state.controllable && !state.media_stopping;
  async function setPower(key: PrivacyKey, enabled: boolean) {
    setPending(true);
    setFailed(false);
    try { await command(state, key, enabled); }
    catch { setFailed(true); }
    finally { setPending(false); }
  }
  return <section className="grid gap-2 rounded-lg border border-theme p-2 text-sm text-theme-primary">
    {keys.filter(key => typeof options[key] === "boolean").map(key => <label key={key}
      className="flex items-center justify-between gap-2">
      <span>{t[key]}</span>
      <span className="flex items-center gap-2">
        <span className="text-xs text-theme-secondary">{options[key] == null ? t.unknown : options[key] ? (state.source === "loona" ? t.allow : t.on) : (state.source === "loona" ? t.denied : t.off)}</span>
        <input type="checkbox" checked={options[key] === true} disabled={!allowed || pending || typeof options[key] !== "boolean"}
          onChange={event => void setPower(key, event.currentTarget.checked)} />
      </span>
    </label>)}
    {state.source === "loona" && state.enabled === true && !state.streaming && <p className="text-xs text-theme-secondary">{t.preview}</p>}
    <p role="status" className="text-xs text-theme-secondary">{pending || state.media_stopping ? t.pending : failed ? t.failed : state.enabled === null ? t.unknown : !allowed ? t.disabled : null}</p>
  </section>;
}
