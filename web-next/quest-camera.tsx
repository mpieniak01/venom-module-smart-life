"use client";

import { CameraTile, ProviderPreview, VisionCameraLink } from "./camera-tile";
import { currentCameraSource, useCameraFeed, type CameraSourceState } from "./camera-source";
import { parseSensorControl, QuestSensorControls, type SensorControl } from "./quest-control";

const api = "/api/vision/v1/quest";
export type QuestState = CameraSourceState & { source_id: "quest"; session_id?: string; control?: SensorControl };

export function parseQuestState(value: unknown): QuestState | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const state = value as Partial<QuestState>;
  if (state.source_id !== "quest" || typeof state.streaming !== "boolean") return null;
  const control = parseSensorControl(state.control);
  return {
    source_id: "quest", available: control?.available === true ? true : state.available ?? null,
    enabled: control?.available === true && control.actual ? Object.values(control.actual).some(Boolean) : state.enabled ?? null,
    streaming: state.streaming && state.enabled === true && control?.actual?.rgb !== false, frame_age_seconds: state.frame_age_seconds ?? null,
    reason: state.reason, session_id: state.session_id, ...(control && { control }),
  };
}

export function useQuestCamera(enabled: boolean) {
  const feed = useCameraFeed(enabled, api + "/status", api + "/ws", parseQuestState, true);
  const state = feed.state && currentCameraSource(feed.state, feed.fresh);
  if (state?.control && !feed.fresh) return { ...feed, state: { ...state, control: { ...state.control,
    available: null, actual: null, state: "unavailable" as const, can_control: false, streaming: false,
  } } };
  return { ...feed, state };
}

const copy = {
  pl: ["Dostępna", "Niedostępna", "Stan nieznany", "Włączona", "Wyłączona", "Na żywo", "Brak obrazu", "Uruchom udostępnianie w goglach", "Stan nieaktualny", "Tylko głębia", "Udostępnij obraz RGB w goglach"],
  en: ["Available", "Unavailable", "Unknown status", "Enabled", "Disabled", "Live", "No video", "Start sharing in the headset", "Stale status", "Depth only", "Share the RGB image in the headset"],
  de: ["Verfügbar", "Nicht verfügbar", "Zustand unbekannt", "Aktiviert", "Deaktiviert", "Live", "Kein Bild", "Freigabe im Headset starten", "Veralteter Status", "Nur Tiefendaten", "RGB-Bild im Headset freigeben"],
};

export function questStatus(state: QuestState, language: keyof typeof copy) {
  const t = copy[language];
  return [state.available === true ? t[0] : state.available === false ? t[1] : t[2],
    state.enabled === true ? t[3] : state.enabled === false ? t[4] : null,
    state.reason === "status_stale" ? t[8] : state.streaming ? t[5] : state.reason === "depth_only" ? t[9] : state.enabled ? t[6] : null].filter(Boolean).join(" · ");
}

export function QuestCamera({ state, language }: { state: QuestState | null | undefined; language: keyof typeof copy }) {
  if (!state) return null;
  return <CameraTile name="Quest 3" subtitle={questStatus(state, language)} actions={<VisionCameraLink language={language} />}>
    {state.control && <QuestSensorControls control={state.control} language={language}
      command={async (sensors, expectedRevision) => {
        const response = await fetch(api + "/control", {
          method: "PUT", cache: "no-store", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...sensors, expected_revision: expectedRevision }), signal: AbortSignal.timeout(6000),
        });
        if (!response.ok) throw Error("command");
        return response.json();
      }} />}
    <ProviderPreview key={state.session_id} streaming={state.streaming} url={api + "/preview.mjpg"} label="Quest 3" language={language} />
    {!state.streaming && !state.control?.can_control && <p role="status" className="text-sm text-theme-secondary">{copy[language][state.reason === "depth_only" ? 10 : 7]}</p>}
  </CameraTile>;
}
