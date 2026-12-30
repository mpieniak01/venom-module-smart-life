"use client";

import { CameraTile, ProviderPreview, VisionCameraLink } from "./camera-tile";
import { currentCameraSource, useCameraFeed, type CameraSourceState } from "./camera-source";

const api = "/api/vision/v1/quest";
export type QuestState = CameraSourceState & { source_id: "quest"; session_id?: string };

export function parseQuestState(value: unknown): QuestState | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const state = value as Partial<QuestState>;
  if (state.source_id !== "quest" || typeof state.streaming !== "boolean") return null;
  return {
    source_id: "quest", available: state.available ?? null, enabled: state.enabled ?? null,
    streaming: state.streaming && state.enabled === true, frame_age_seconds: state.frame_age_seconds ?? null,
    reason: state.reason, session_id: state.session_id,
  };
}

export function useQuestCamera(enabled: boolean) {
  const feed = useCameraFeed(enabled, api + "/status", api + "/ws", parseQuestState, true);
  return { ...feed, state: feed.state && currentCameraSource(feed.state, feed.fresh) };
}

const copy = {
  pl: ["Dostępna", "Niedostępna", "Stan nieznany", "Włączona", "Wyłączona", "Na żywo", "Brak obrazu", "Uruchom udostępnianie w goglach", "Stan nieaktualny"],
  en: ["Available", "Unavailable", "Unknown status", "Enabled", "Disabled", "Live", "No video", "Start sharing in the headset", "Stale status"],
  de: ["Verfügbar", "Nicht verfügbar", "Zustand unbekannt", "Aktiviert", "Deaktiviert", "Live", "Kein Bild", "Freigabe im Headset starten", "Veralteter Status"],
};

export function questStatus(state: QuestState, language: keyof typeof copy) {
  const t = copy[language];
  return [state.available === true ? t[0] : state.available === false ? t[1] : t[2],
    state.enabled === true ? t[3] : state.enabled === false ? t[4] : null,
    state.reason === "status_stale" ? t[8] : state.streaming ? t[5] : state.enabled ? t[6] : null].filter(Boolean).join(" · ");
}

export function QuestCamera({ state, language }: { state: QuestState | null | undefined; language: keyof typeof copy }) {
  if (!state) return null;
  return <CameraTile name="Quest 3" subtitle={questStatus(state, language)} actions={<VisionCameraLink language={language} />}>
    <ProviderPreview key={state.session_id} streaming={state.streaming} url={api + "/preview.mjpg"} label="Quest 3" language={language} />
    {!state.streaming && <p role="status" className="text-sm text-theme-secondary">{copy[language][7]}</p>}
  </CameraTile>;
}
