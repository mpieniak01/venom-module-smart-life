"use client";

import { useEffect, useState } from "react";

type Language = "pl" | "en" | "de";
export type QuestSensors = { rgb: boolean; depth: boolean; pose: boolean };
export type SensorControl = {
  available: boolean | null;
  state: "idle" | "starting" | "active" | "stopping" | "error" | "unavailable";
  desired: QuestSensors | null;
  actual: QuestSensors | null;
  revision: number | null;
  applied_revision: number | null;
  reason: string;
  capabilities: QuestSensors;
  can_control: boolean;
  streaming: boolean;
};
const keys = ["rgb", "depth", "pose"] as const;
const disabledSensors = { rgb: false, depth: false, pose: false };

function sensorMap(value: unknown): value is QuestSensors {
  return !!value && typeof value === "object" && keys.every(key => typeof (value as QuestSensors)[key] === "boolean");
}
function revision(value: unknown): value is number | null {
  return value === null || (typeof value === "number" && Number.isSafeInteger(value) && value >= 0);
}

export function parseSensorControl(value: unknown): SensorControl | undefined {
  if (!value || typeof value !== "object") return undefined;
  const control = value as SensorControl;
  if (![true, false, null].includes(control.available) ||
    !["idle", "starting", "active", "stopping", "error", "unavailable"].includes(control.state) ||
    !(control.desired === null || sensorMap(control.desired)) ||
    !(control.actual === null || sensorMap(control.actual)) ||
    !sensorMap(control.capabilities) || !revision(control.revision) || !revision(control.applied_revision) ||
    typeof control.can_control !== "boolean" || typeof control.streaming !== "boolean" || typeof control.reason !== "string") {
    return undefined;
  }
  return control;
}

const copy = {
  pl: {
    title: "Pomiary Quest", idle: "Pomiary zatrzymane", starting: "Uruchamianie pomiarów", active: "Pomiary aktywne",
    stopping: "Zatrzymywanie pomiarów", error: "Błąd pomiarów", unavailable: "Stan pomiarów nieznany",
    start: "Włącz pomiary", stop: "Wyłącz pomiary", sensors: "Poszczególne pomiary",
    rgb: "Kamera RGB", depth: "Pomiar głębi", pose: "Przesył pozycji i orientacji",
    waiting: "Oczekiwanie na potwierdzenie gogli", failure: "Nie potwierdzono polecenia. Sprawdź bieżący stan.",
    noControl: "Sterowanie wymaga aktywnej zgody w goglach.",
    system: "Praca systemowego śledzenia Questa zależy od systemu gogli.",
  },
  en: {
    title: "Quest measurements", idle: "Measurements stopped", starting: "Starting measurements", active: "Measurements active",
    stopping: "Stopping measurements", error: "Measurement error", unavailable: "Measurement status unknown",
    start: "Enable measurements", stop: "Disable measurements", sensors: "Individual measurements",
    rgb: "RGB camera", depth: "Depth measurement", pose: "Position and orientation sharing",
    waiting: "Waiting for headset confirmation", failure: "Command not confirmed. Check the current status.",
    noControl: "Control requires active consent in the headset.",
    system: "Quest system tracking is managed by the headset.",
  },
  de: {
    title: "Quest-Messungen", idle: "Messungen gestoppt", starting: "Messungen werden gestartet", active: "Messungen aktiv",
    stopping: "Messungen werden gestoppt", error: "Messfehler", unavailable: "Messstatus unbekannt",
    start: "Messungen aktivieren", stop: "Messungen deaktivieren", sensors: "Einzelne Messungen",
    rgb: "RGB-Kamera", depth: "Tiefenmessung", pose: "Position und Ausrichtung teilen",
    waiting: "Warte auf Bestätigung des Headsets", failure: "Befehl nicht bestätigt. Aktuellen Status prüfen.",
    noControl: "Die Steuerung erfordert eine aktive Freigabe im Headset.",
    system: "Das Quest-Systemtracking wird vom Headset verwaltet.",
  },
};

export type QuestControlCommand = (sensors: QuestSensors, expectedRevision: number) => Promise<unknown>;

export function QuestSensorControls({ control, language, command }: {
  control?: SensorControl;
  language: Language;
  command: QuestControlCommand;
}) {
  const t = copy[language];
  const [submitting, setSubmitting] = useState(false);
  const [waitingRevision, setWaitingRevision] = useState<number>();
  const [failed, setFailed] = useState(false);
  const serverRevision = control?.revision;
  const appliedRevision = control?.applied_revision;
  const waiting = control?.can_control === true && control.state !== "error" && waitingRevision !== undefined &&
    (appliedRevision == null || appliedRevision < waitingRevision);
  useEffect(() => {
    if (waitingRevision === undefined) return;
    if (!waiting) {
      setWaitingRevision(undefined);
      return;
    }
    const timer = setTimeout(() => { setWaitingRevision(undefined); setFailed(true); }, 12000);
    return () => clearTimeout(timer);
  }, [waiting, waitingRevision]);

  if (!control) return null;
  const online = control.available === true;
  const actual = online ? control.actual : null;
  const desired = control.desired;
  const active = !!actual && keys.some(key => actual[key]);
  const requested = !!desired && keys.some(key => desired[key]);
  const transitioning = online && (control.state === "starting" || control.state === "stopping" ||
    control.revision !== control.applied_revision && control.state !== "error");
  const pending = submitting || waiting || transitioning;
  const authorized = online && control.can_control && control.revision != null && keys.some(key => control.capabilities[key]);
  const enabled = authorized && !!actual && !!desired && !pending;
  const stopRequested = active || requested;
  const canCancel = authorized && stopRequested && !submitting && (waitingRevision === undefined || (serverRevision != null && serverRevision >= waitingRevision)) && control.state !== "stopping";
  const masterEnabled = stopRequested ? canCancel : enabled;

  async function send(sensors: QuestSensors, permitted = enabled) {
    if (!permitted || control?.revision == null) return;
    setSubmitting(true);
    setFailed(false);
    try {
      const result = parseSensorControl(await command(sensors, control.revision));
      if (!result || result.revision == null || result.state === "error") throw Error("command");
      setWaitingRevision(result.revision);
    } catch { setFailed(true); }
    finally { setSubmitting(false); }
  }

  return <section aria-label={t.title} className="grid min-w-0 gap-2 rounded-lg border border-theme p-3" data-quest-control>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span role="status" aria-live="polite" className="text-sm font-medium">{t[online ? control.state : "unavailable"]}</span>
      <button type="button" className="rounded-lg border border-theme px-3 py-1.5 text-sm disabled:opacity-50"
        disabled={!masterEnabled} aria-busy={pending}
        onClick={() => void send(stopRequested ? disabledSensors : control.capabilities, masterEnabled)}>
        {stopRequested ? t.stop : t.start}
      </button>
    </div>
    {pending && <small role="status" className="text-theme-secondary">{t.waiting}</small>}
    {failed && <small role="alert" className="text-theme-secondary">{t.failure}</small>}
    {!control.can_control && <small className="text-theme-secondary">{t.noControl}</small>}
    <details>
      <summary className="cursor-pointer text-sm">{t.sensors}</summary>
      <div className="mt-2 grid gap-2">
        {keys.map(key => <label key={key} className="flex min-w-0 items-center gap-2 text-sm">
          <input type="checkbox" checked={actual?.[key] === true}
            disabled={!enabled || !control.capabilities[key]}
            onChange={event => desired && void send({ ...desired, [key]: event.currentTarget.checked })} />
          <span>{t[key]}</span>
        </label>)}
      </div>
      <small className="mt-2 block text-theme-secondary">{t.system}</small>
    </details>
  </section>;
}
