"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";

import { api } from "./devices";

type PatrolMode = "Panoramic Cruise" | "Fixed Point Cruise";
type RecordingMode = "No Record" | "Motion Record" | "All Record";
type Controls = {
  camera_on: boolean;
  presets: { id: number; name: string | null }[];
  active_preset: number | null;
  preset_available: boolean;
  patrol: boolean | null;
  patrol_mode: PatrolMode | null;
  patrol_modes: PatrolMode[];
  human_tracking: boolean | null;
  recording_mode?: RecordingMode | null;
  recording_modes?: RecordingMode[];
};
type Command =
  | { action: "preset"; position: number }
  | { action: "patrol" | "human_tracking"; enabled: boolean }
  | { action: "patrol_mode"; mode: PatrolMode }
  | { action: "recording_mode"; mode: RecordingMode };
type Result = { state: Controls; confirmed: boolean };

const copy = {
  pl: {
    recording: "Nagrywanie w kamerze", recordings: { "No Record": "Wyłączone", "Motion Record": "Po wykryciu ruchu", "All Record": "Ciągłe" },
    title: "Sterowanie kamerą", preset: "Zapisana pozycja", choose: "Wybierz pozycję",
    position: "Pozycja", set: "Ustaw", patrol: "Patrol", mode: "Tryb patrolu",
    panoramic: "Panoramiczny", fixed: "Po zapisanych punktach", tracking: "Śledzenie człowieka",
    loading: "Sprawdzam sterowanie…", loadError: "Sterowanie kamerą niedostępne.",
    off: "Włącz kamerę, aby zmienić ustawienia ruchu.",
    queued: "Home Assistant przyjął polecenie.", sending: "Wysyłam polecenie…",
    confirmed: "Home Assistant potwierdził ustawienie.", error: "Nie udało się zmienić ustawienia.",
  },
  en: {
    recording: "Camera recording", recordings: { "No Record": "Off", "Motion Record": "On motion", "All Record": "Continuous" },
    title: "Camera controls", preset: "Saved position", choose: "Choose a position",
    position: "Position", set: "Go to", patrol: "Patrol", mode: "Patrol mode",
    panoramic: "Panoramic", fixed: "Saved points", tracking: "Human tracking",
    loading: "Checking camera controls…", loadError: "Camera controls are unavailable.",
    off: "Turn on the camera to change movement settings.",
    queued: "Home Assistant accepted the command.", sending: "Sending command…",
    confirmed: "Home Assistant confirmed the setting.", error: "Could not change the setting.",
  },
  de: {
    recording: "Kameraaufzeichnung", recordings: { "No Record": "Aus", "Motion Record": "Bei Bewegung", "All Record": "Durchgehend" },
    title: "Kamerasteuerung", preset: "Gespeicherte Position", choose: "Position auswählen",
    position: "Position", set: "Anfahren", patrol: "Patrouille", mode: "Patrouillenmodus",
    panoramic: "Panorama", fixed: "Gespeicherte Punkte", tracking: "Personenverfolgung",
    loading: "Kamerasteuerung wird geprüft…", loadError: "Kamerasteuerung ist nicht verfügbar.",
    off: "Schalte die Kamera ein, um die Bewegungseinstellungen zu ändern.",
    queued: "Home Assistant hat den Befehl angenommen.", sending: "Befehl wird gesendet…",
    confirmed: "Home Assistant hat die Einstellung bestätigt.", error: "Die Einstellung konnte nicht geändert werden.",
  },
} as const;

const selectClass = "min-w-0 w-full rounded-md border border-theme bg-theme-surface px-2 py-1.5 text-sm text-theme-primary disabled:opacity-50";

export function CameraControls({ entityId, language }: { entityId: string; language: string }) {
  const [controls, setControls] = useState<Controls | "disabled" | "error">();
  const [selected, setSelected] = useState<number | null>(null);
  const [feedback, setFeedback] = useState<"sending" | "queued" | "confirmed" | "error">();
  const pending = useRef(false);
  const revision = useRef(0);
  const lifetime = useRef<AbortController | null>(null);
  const endpoint = api + "/devices/" + encodeURIComponent(entityId) + "/camera-control";
  const label = copy[language as keyof typeof copy] ?? copy.pl;

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    let reading = false;
    let enabled = true;
    async function read() {
      if (!enabled || reading || pending.current || document.visibilityState === "hidden") return;
      const start = revision.current;
      reading = true;
      try {
        const response = await fetch(endpoint, { cache: "no-store", signal: controller.signal });
        if (controller.signal.aborted || start !== revision.current) return;
        if (response.status === 404) {
          enabled = false;
          setControls("disabled");
        } else if (response.ok) {
          const value: Controls = await response.json();
          if (!controller.signal.aborted && start === revision.current) setControls(value);
        } else {
          setControls("error");
        }
      } catch {
        if (!controller.signal.aborted && start === revision.current) setControls("error");
      } finally {
        reading = false;
      }
    }
    void read();
    const timer = window.setInterval(() => void read(), 5000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [endpoint]);

  async function send(command: Command) {
    const controller = lifetime.current;
    if (!controller || pending.current) return;
    pending.current = true;
    revision.current++;
    setFeedback("sending");
    try {
      const response = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(command),
        signal: controller.signal,
      });
      if (!response.ok) throw new Error("Camera control failed");
      const result: Result = await response.json();
      if (!controller.signal.aborted) {
        setControls(result.state);
        setFeedback(command.action !== "preset" && result.confirmed ? "confirmed" : "queued");
      }
    } catch {
      if (!controller.signal.aborted) setFeedback("error");
    } finally {
      pending.current = false;
    }
  }

  if (controls === "disabled") return null;
  if (!controls || controls === "error") {
    return <p role="status" className="text-sm text-theme-secondary">
      {controls === "error" ? label.loadError : label.loading}
    </p>;
  }
  const position = controls.presets.some(item => item.id === selected)
    ? selected
    : controls.active_preset;
  const disabled = !controls.camera_on || feedback === "sending";

  return <section aria-label={label.title} className="space-y-3 rounded-xl border border-theme bg-theme-overlay px-3 py-3">
    <h3 className="text-sm font-medium text-theme-primary">{label.title}</h3>
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="flex items-end gap-2">
        <label className="min-w-0 flex-1 space-y-1 text-sm text-theme-secondary">
          <span>{label.preset}</span>
          <select className={selectClass} value={position ?? ""} disabled={disabled || !controls.preset_available || !controls.presets.length}
            onChange={event => setSelected(Number(event.currentTarget.value))}>
            <option value="" disabled>{label.choose}</option>
            {controls.presets.map(preset => <option key={preset.id} value={preset.id}>
              {preset.name || label.position + " " + preset.id}
            </option>)}
          </select>
        </label>
        <Button type="button" size="sm" variant="outline"
          disabled={disabled || !controls.preset_available || position === null}
          onClick={() => position !== null && void send({ action: "preset", position })}>
          {label.set}
        </Button>
      </div>
      <label className="min-w-0 space-y-1 text-sm text-theme-secondary">
        <span>{label.mode}</span>
        <select className={selectClass} value={controls.patrol_mode ?? ""}
          disabled={disabled || !controls.patrol_modes.length}
          onChange={event => void send({ action: "patrol_mode", mode: event.currentTarget.value as PatrolMode })}>
          <option value="" disabled>—</option>
          {controls.patrol_modes.map(mode => <option key={mode} value={mode}>
            {mode === "Panoramic Cruise" ? label.panoramic : label.fixed}
          </option>)}
        </select>
      </label>
    </div>
    {Boolean(controls.recording_modes?.length) && <label className="block space-y-1 text-sm text-theme-secondary">
      <span>{label.recording}</span>
      <select className={selectClass} value={controls.recording_mode ?? ""} disabled={disabled}
        onChange={event => void send({ action: "recording_mode", mode: event.currentTarget.value as RecordingMode })}>
        <option value="" disabled>—</option>
        {controls.recording_modes?.map(mode => <option key={mode} value={mode}>{label.recordings[mode]}</option>)}
      </select>
    </label>}
    <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm text-theme-primary">
      <label className="inline-flex items-center gap-2">
        <input type="checkbox" role="switch" checked={controls.patrol === true} disabled={disabled || controls.patrol === null}
          onChange={event => void send({ action: "patrol", enabled: event.currentTarget.checked })} />
        {label.patrol}
      </label>
      <label className="inline-flex items-center gap-2">
        <input type="checkbox" role="switch" checked={controls.human_tracking === true} disabled={disabled || controls.human_tracking === null}
          onChange={event => void send({ action: "human_tracking", enabled: event.currentTarget.checked })} />
        {label.tracking}
      </label>
    </div>
    {(!controls.camera_on || feedback) && <p role="status" className="text-sm text-theme-secondary">
      {!controls.camera_on ? label.off : feedback && label[feedback]}
    </p>}
  </section>;
}
