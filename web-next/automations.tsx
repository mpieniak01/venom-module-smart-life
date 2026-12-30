"use client";

import { Fan } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";

import { PanelPlaceholder } from "./panel-placeholder";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";

import { api } from "./devices";

type Scalar = boolean | number | string;
type StateChange = {
  type: "state_change"; device_id: string; capability: string;
  to: Scalar; from_value?: Scalar | null; max_age_seconds: number;
};
type RpmFall = {
  type: "rpm_fall"; device_id: string; high: number; low: number;
  stable_seconds: number; max_age_seconds: number;
};
type Rule = {
  id: string; name: string; revision: number; enabled: boolean;
  trigger: StateChange | RpmFall;
  action: { type: "scene"; scene_id: string } |
    { type: "purifier_boost"; device_id: string; level: number; duration_seconds: number };
};
type Device = { id: string; name: string; capabilities: string[]; boost_guaranteed: boolean; boost_venom_timer?: boolean; boost_supervised?: boolean };
type Capabilities = { vision_labels?: Record<string, Partial<Record<string,string>>>; devices: Device[]; scenes: { id: string; name: string }[] };
type EditorSelection = { rule?: Rule; purifier?: Device };
type Run = {
  id: string; status: string; started_at: string; updated_at: string; deadline?: string | null;
  reason: string; error?: string | null; confirmed?: boolean | null;
};
type ExecutionState = {
  rule_id: string; status: string; deadline: string | null;
  restored: boolean | null; confirmation_delayed: boolean;
};
type ExecutionSnapshot = { server_time: string; runs: ExecutionState[] };
type ExecutionFeed = { offset: number; runs: ExecutionState[] };
type Decision = { triggered: boolean; reason: string; observed_at?: string | null };
type Simulation = { decision: Decision };
type ValueKind = "text" | "number" | "boolean";

const messages = {
  pl: {
    visionHelp: "Wybierz zaufane źródło Vision. Zmianę potwierdzają dwie kolejne klatki. Brak obrazu nie oznacza zniknięcia obiektu.",
    visionLabels: {"vision.person":"Osoba","vision.motion":"Ruch obiektu","vision.objects":"Liczba wykrytych obszarów","vision.chair":"Krzesło","vision.door":"Drzwi","vision.table":"Stół","vision.bottle":"Butelka","vision.plant":"Roślina","vision.sofa":"Kanapa","vision.car":"Samochód","vision.bicycle":"Rower","vision.monitor":"Monitor","vision.television":"Telewizor","vision.cabinet":"Szafka","vision.curtain":"Zasłona","vision.lamp":"Lampa","vision.animal":"Zwierzę"},
    tab: "Automatyzacje", add: "Nowa automatyzacja", refresh: "Odśwież", empty: "Brak automatyzacji.",
    name: "Nazwa", edit: "Edytuj", remove: "Usuń", confirmDelete: "Usunąć automatyzację?",
    enabled: "Włączona", disabled: "Wyłączona",
    trigger: "Warunek uruchomienia", stateChange: "Zmiana stanu", rpmFall: "Spadek obrotów",
    configure: "Ustaw dodatkowe oczyszczanie", noRule: "Brak skonfigurowanej reguły.",
    noRpm: "Do konfiguracji tej reguły urządzenie musi udostępniać odczyt obrotów.",
    ruleSwitch: "Automatyzacja", extraTime: "Dodatkowy czas pracy", seconds: "s", rpmUnit: "obr./min",
    autoFall: "Start tylko wtedy, gdy oczyszczacz jest włączony, pracuje w trybie Auto i jego obroty spadną z wysokich na niskie.",
    afterBoost: "Po dodatkowej pracy urządzenie wraca do trybu Auto.",
    venomTimer: "Venom przywraca tryb Auto po upływie ustawionego czasu. W razie przerwy ponawia próbę po odzyskaniu połączenia.",
    supervisedState: "Próba nadzorowana", durationForTest: "Próba nadzorowana wymaga czasu pracy poniżej 300 s.",
    device: "Urządzenie", capability: "Odczyt", choose: "Wybierz", value: "Wartość docelowa",
    previous: "Poprzednia wartość (opcjonalna)", valueType: "Typ wartości", previousType: "Typ poprzedniej wartości", text: "Tekst",
    number: "Liczba", boolean: "Logiczny", yes: "Tak", no: "Nie",
    high: "Wysoki próg (obr./min)", low: "Niski próg (obr./min)", stable: "Czas potwierdzenia (s)",
    maxAge: "Maksymalny wiek odczytu (s)", action: "Działanie", scene: "Uruchom scenę",
    boost: "Dodatkowe oczyszczanie", sceneName: "Scena", level: "Poziom ręczny", duration: "Czas pracy (s)",
    supervise: "Test nadzorowany (5 min)", stop: "Zakończ test", supervised: "Reguła czeka na warunek do",
    unsupported: "Dla tego oczyszczacza nie potwierdzono automatycznego powrotu do trybu Auto.",
    save: "Zapisz", cancel: "Anuluj", close: "Zamknij", loading: "Wczytywanie…",
    failed: "Operacja się nie powiodła. Sprawdź połączenie z Venomem i spróbuj ponownie.",
    conflict: "Automatyzacja zmieniła się od czasu otwarcia. Odśwież listę i ponów edycję.",
    invalid: "Sprawdź poprawność ustawień automatyzacji.", badThresholds: "Niski próg musi być niższy od wysokiego.",
    runs: "Historia wykonań", noRuns: "Brak wykonań.", inspect: "Sprawdź wykonania i symuluj",
    simulate: "Symuluj", simulation: "Symulacja", samples: "Zapisane odczyty (opcjonalnie, tablica JSON)",
    sampleHelp: "Puste pole używa aktualnego odczytu. Do oceny przejścia podaj chronologiczną serię odczytów z polem observed_at zawierającym datę i strefę czasową.",
    invalidSamples: "Podaj tablicę od 1 do 120 odczytów w formacie JSON.",
    triggered: "Warunek spełniony", notTriggered: "Warunek niespełniony",
    confirmed: "Potwierdzone", unconfirmed: "Brak potwierdzenia", until: "Termin zakończenia",
    pending: "Oczekuje", applying: "Uruchamianie", boosting: "Dodatkowe oczyszczanie",
    execution: "Stan wykonania", waiting: "Czeka na warunek", inactive: "Wstrzymana",
    executionUnavailable: "Brak bieżących danych z Venoma",
    autoCountdown: "Powrót do Auto za", autoDeadline: "Zapisany termin powrotu do Auto",
    awaitingAuto: "Oczekuje na potwierdzenie powrotu do Auto", restoringAuto: "Przywracanie trybu Auto",
    retryingAuto: "Venom ponawia przywracanie trybu Auto", autoConfirmed: "Powrót do Auto potwierdzony",
    lastExecution: "Ostatnie wykonanie",
    restoring: "Przywracanie ustawień", succeeded: "Zakończone", cancelled: "Anulowane", failedRun: "Błąd",
  },
  en: {
    visionHelp: "Choose a trusted Vision source. Two consecutive frames confirm each change. Missing video does not mean an object disappeared.",
    visionLabels: {"vision.person":"Person","vision.motion":"Object motion","vision.objects":"Detected region count","vision.chair":"Chair","vision.door":"Door","vision.table":"Table","vision.bottle":"Bottle","vision.plant":"Plant","vision.sofa":"Sofa","vision.car":"Car","vision.bicycle":"Bicycle","vision.monitor":"Monitor","vision.television":"TV","vision.cabinet":"Cabinet","vision.curtain":"Curtain","vision.lamp":"Lamp","vision.animal":"Animal"},
    tab: "Automations", add: "New automation", refresh: "Refresh", empty: "No automations.",
    name: "Name", edit: "Edit", remove: "Delete", confirmDelete: "Delete this automation?",
    enabled: "Enabled", disabled: "Disabled",
    trigger: "Trigger", stateChange: "State change", rpmFall: "RPM drop",
    configure: "Set up extra purification", noRule: "No rule configured.",
    noRpm: "This rule needs an RPM reading from the device.",
    ruleSwitch: "Automation", extraTime: "Extra run time", seconds: "s", rpmUnit: "RPM",
    autoFall: "Starts only when the purifier is on and running in Auto mode and the fan slows from high to low speed.",
    afterBoost: "The purifier returns to Auto mode after the extra run.",
    venomTimer: "Venom restores Auto when the timer ends. If the connection drops, Venom retries once it reconnects.",
    supervisedState: "Supervised trial", durationForTest: "A supervised trial requires a run time below 300 s.",
    device: "Device", capability: "Reading", choose: "Select", value: "Target value",
    previous: "Previous value (optional)", valueType: "Value type", previousType: "Previous value type", text: "Text",
    number: "Number", boolean: "Boolean", yes: "Yes", no: "No",
    high: "High threshold (RPM)", low: "Low threshold (RPM)", stable: "Confirmation time (s)",
    maxAge: "Maximum reading age (s)", action: "Action", scene: "Run scene",
    boost: "Extra purification", sceneName: "Scene", level: "Manual level", duration: "Duration (s)",
    supervise: "Supervised test (5 min)", stop: "End test", supervised: "The rule is waiting for its trigger until",
    unsupported: "Automatic return to Auto mode has not been verified for this purifier.",
    save: "Save", cancel: "Cancel", close: "Close", loading: "Loading…",
    failed: "The operation failed. Check the connection to Venom and try again.",
    conflict: "The automation changed after you opened it. Refresh the list and edit it again.",
    invalid: "Check the automation settings.", badThresholds: "The low threshold must be below the high threshold.",
    runs: "Run history", noRuns: "No runs.", inspect: "Review runs and simulate",
    simulate: "Simulate", simulation: "Simulation", samples: "Recorded readings (optional JSON array)",
    sampleHelp: "Leave blank to use the current reading. To evaluate a transition, provide readings in chronological order with a time zone in each observed_at timestamp.",
    invalidSamples: "Enter a JSON array with 1 to 120 readings.",
    triggered: "Condition met", notTriggered: "Condition unmet",
    confirmed: "Confirmed", unconfirmed: "Confirmation unavailable", until: "Deadline",
    pending: "Pending", applying: "Starting", boosting: "Extra purification",
    execution: "Run status", waiting: "Waiting for trigger", inactive: "Paused",
    executionUnavailable: "Live status from Venom unavailable",
    autoCountdown: "Return to Auto in", autoDeadline: "Saved deadline for return to Auto",
    awaitingAuto: "Waiting for confirmation of return to Auto", restoringAuto: "Restoring Auto mode",
    retryingAuto: "Venom is retrying the return to Auto", autoConfirmed: "Return to Auto confirmed",
    lastExecution: "Last run",
    restoring: "Restoring settings", succeeded: "Completed", cancelled: "Cancelled", failedRun: "Failed",
  },
  de: {
    visionHelp: "Wähle eine vertrauenswürdige Vision-Quelle. Zwei aufeinanderfolgende Bilder bestätigen Änderungen. Ein Bildausfall zählt nicht als Verschwinden.",
    visionLabels: {"vision.person":"Person","vision.motion":"Objektbewegung","vision.objects":"Anzahl erkannter Bereiche","vision.chair":"Stuhl","vision.door":"Tür","vision.table":"Tisch","vision.bottle":"Flasche","vision.plant":"Pflanze","vision.sofa":"Sofa","vision.car":"Auto","vision.bicycle":"Fahrrad","vision.monitor":"Monitor","vision.television":"Fernseher","vision.cabinet":"Schrank","vision.curtain":"Vorhang","vision.lamp":"Lampe","vision.animal":"Tier"},
    tab: "Automatisierungen", add: "Neue Automatisierung", refresh: "Aktualisieren", empty: "Keine Automatisierungen.",
    name: "Name", edit: "Bearbeiten", remove: "Löschen", confirmDelete: "Automatisierung löschen?",
    enabled: "Aktiviert", disabled: "Deaktiviert",
    trigger: "Auslöser", stateChange: "Zustandsänderung", rpmFall: "Drehzahlabfall",
    configure: "Zusätzliche Luftreinigung einrichten", noRule: "Keine Regel eingerichtet.",
    noRpm: "Diese Regel benötigt einen Drehzahlmesswert vom Gerät.",
    ruleSwitch: "Automatisierung", extraTime: "Zusätzliche Laufzeit", seconds: "s", rpmUnit: "U/min",
    autoFall: "Startet nur, wenn der Luftreiniger eingeschaltet ist, im Automatikmodus läuft und die Drehzahl von hoch auf niedrig sinkt.",
    afterBoost: "Nach der zusätzlichen Laufzeit kehrt das Gerät in den Automatikmodus zurück.",
    venomTimer: "Venom stellt den Automatikmodus nach Ablauf des Timers wieder her. Nach einer Unterbrechung versucht Venom es erneut, sobald die Verbindung wieder verfügbar ist.",
    supervisedState: "Beaufsichtigter Test", durationForTest: "Ein beaufsichtigter Test benötigt eine Laufzeit unter 300 s.",
    device: "Gerät", capability: "Messwert", choose: "Auswählen", value: "Zielwert",
    previous: "Vorheriger Wert (optional)", valueType: "Werttyp", previousType: "Vorheriger Werttyp", text: "Text",
    number: "Zahl", boolean: "Boolesch", yes: "Ja", no: "Nein",
    high: "Oberer Grenzwert (U/min)", low: "Unterer Grenzwert (U/min)", stable: "Bestätigungszeit (s)",
    maxAge: "Maximales Messwertalter (s)", action: "Aktion", scene: "Szene ausführen",
    boost: "Zusätzliche Luftreinigung", sceneName: "Szene", level: "Manuelle Stufe", duration: "Dauer (s)",
    supervise: "Beaufsichtigter Test (5 Min.)", stop: "Test beenden", supervised: "Die Regel wartet auf ihren Auslöser bis",
    unsupported: "Die automatische Rückkehr in den Automatikmodus ist für diesen Luftreiniger nicht bestätigt.",
    save: "Speichern", cancel: "Abbrechen", close: "Schließen", loading: "Wird geladen…",
    failed: "Der Vorgang ist fehlgeschlagen. Prüfe die Verbindung zu Venom und versuche es erneut.",
    conflict: "Die Automatisierung wurde zwischenzeitlich geändert. Aktualisiere die Liste und bearbeite sie erneut.",
    invalid: "Prüfe die Einstellungen der Automatisierung.", badThresholds: "Der untere Grenzwert muss kleiner als der obere sein.",
    runs: "Ausführungsverlauf", noRuns: "Keine Ausführungen.", inspect: "Ausführungen prüfen und simulieren",
    simulate: "Simulieren", simulation: "Simulation", samples: "Aufgezeichnete Messwerte (optionales JSON-Array)",
    sampleHelp: "Ein leeres Feld verwendet den aktuellen Messwert. Für einen Übergang gib die Messwerte chronologisch mit Zeitzone in jedem observed_at-Zeitstempel ein.",
    invalidSamples: "Gib ein JSON-Array mit 1 bis 120 Messwerten ein.",
    triggered: "Bedingung erfüllt", notTriggered: "Bedingung nicht erfüllt",
    confirmed: "Bestätigt", unconfirmed: "Keine Bestätigung", until: "Frist",
    pending: "Ausstehend", applying: "Wird gestartet", boosting: "Zusätzliche Luftreinigung",
    execution: "Ausführungsstatus", waiting: "Wartet auf Auslöser", inactive: "Pausiert",
    executionUnavailable: "Kein aktueller Status von Venom verfügbar",
    autoCountdown: "Rückkehr zur Automatik in", autoDeadline: "Gespeicherter Zeitpunkt für die Rückkehr zur Automatik",
    awaitingAuto: "Wartet auf Bestätigung der Rückkehr zur Automatik", restoringAuto: "Automatikmodus wird wiederhergestellt",
    retryingAuto: "Venom versucht erneut, den Automatikmodus wiederherzustellen", autoConfirmed: "Rückkehr zur Automatik bestätigt",
    lastExecution: "Letzte Ausführung",
    restoring: "Einstellungen werden wiederhergestellt", succeeded: "Abgeschlossen",
    cancelled: "Abgebrochen", failedRun: "Fehlgeschlagen",
  },
};

export function automationCopy(language: string) {
  return messages[language as keyof typeof messages] ?? messages.en;
}

type Copy = ReturnType<typeof automationCopy>;
type Status = "failed" | "conflict" | "invalid" | "badThresholds" | "invalidSamples";

const reasonText: Record<string, [string, string, string]> = {
  baseline: ["Zapisano punkt odniesienia.", "Baseline recorded.", "Referenzwert erfasst."],
  disabled: ["Automatyzacja jest wyłączona.", "The automation is disabled.", "Die Automatisierung ist deaktiviert."],
  no_matching_transition: ["Brak pasującej zmiany stanu.", "No matching state change.", "Keine passende Zustandsänderung."],
  stale_observation: ["Odczyt jest zbyt stary.", "The reading is too old.", "Der Messwert ist zu alt."],
  different_source: ["Odczyt pochodzi z innego źródła.", "The reading is from another source.", "Der Messwert stammt aus einer anderen Quelle."],
  duplicate_or_out_of_order: ["Odczyt jest powtórzony lub poza kolejnością.", "Duplicate or out-of-order reading.", "Doppelter oder falsch sortierter Messwert."],
  unavailable: ["Odczyt jest niedostępny.", "The reading is unavailable.", "Der Messwert ist nicht verfügbar."],
  purifier_not_sampling_in_auto: ["Oczyszczacz musi pracować w trybie Auto.", "The purifier must be running in Auto mode.", "Der Luftreiniger muss im Automatikmodus laufen."],
  purifier_not_in_auto: ["Podbicie pominięto, ponieważ oczyszczacz nie pracował w trybie Auto.", "The extra run was skipped because the purifier was not running in Auto mode.", "Der Zusatzlauf wurde übersprungen, weil der Luftreiniger nicht im Automatikmodus lief."],
  waiting_for_rise: ["Oczekiwanie na wzrost obrotów.", "Waiting for RPM to rise.", "Warten auf einen Drehzahlanstieg."],
  waiting_for_band: ["Odczyt poza progiem.", "The reading is outside the threshold.", "Messwert außerhalb des Grenzbereichs."],
  confirming_high: ["Trwa potwierdzanie wysokich obrotów.", "Confirming high RPM.", "Hohe Drehzahl wird bestätigt."],
  armed: ["Wysokie obroty potwierdzone.", "High RPM confirmed.", "Hohe Drehzahl bestätigt."],
  confirming_low: ["Trwa potwierdzanie spadku obrotów.", "Confirming the RPM drop.", "Drehzahlabfall wird bestätigt."],
  rpm_fell: ["Potwierdzono spadek obrotów.", "RPM drop confirmed.", "Drehzahlabfall bestätigt."],
  state_changed: ["Potwierdzono zmianę stanu.", "State change confirmed.", "Zustandsänderung bestätigt."],
};

type TextKey = { [K in keyof Copy]: Copy[K] extends string ? K : never }[keyof Copy];
const runStatus: Record<string, TextKey> = {
  pending: "pending", applying: "applying", boosting: "boosting", restoring: "restoring",
  succeeded: "succeeded", cancelled: "cancelled", failed: "failedRun",
};

const inputClass = "h-10 w-full rounded-md border border-theme bg-theme-surface px-2 text-sm text-theme-primary";
const cardClass = "min-w-0 space-y-3 rounded-lg border border-theme bg-theme-surface p-3 sm:p-4";

function canEnableBoost(device?: Device) {
  return Boolean(device?.boost_guaranteed || device?.boost_venom_timer);
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="block min-w-0 space-y-1 text-sm"><span>{label}</span>{children}</label>;
}

function NumberField({ label, name, value, min, max, step = 1 }: {
  label: string; name: string; value?: number; min: number; max: number; step?: number | "any";
}) {
  return <Field label={label}>
    <input className={inputClass} name={name} type="number" defaultValue={value} min={min} max={max} step={step} required />
  </Field>;
}

function Options({ items, choose }: { items: { id: string; name: string }[]; choose: string }) {
  return <><option value="">{choose}</option>
    {items.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</>;
}

function valueKind(value: Scalar | null | undefined): ValueKind {
  if (typeof value === "number") return "number";
  if (typeof value === "boolean") return "boolean";
  return "text";
}

function ValueField({ label, name, kind, value, optional, objectCount, copy }: {
  label: string; name: string; kind: ValueKind; value?: Scalar | null; optional?: boolean; objectCount?: boolean; copy: Copy;
}) {
  return <Field label={label}>{kind === "boolean" ?
    <select name={name} className={inputClass} defaultValue={typeof value === "boolean" ? String(value) : ""} required={!optional}>
      <option value="">{copy.choose}</option><option value="true">{copy.yes}</option><option value="false">{copy.no}</option>
    </select> :
    <input className={inputClass} name={name} defaultValue={valueKind(value) === kind ? String(value ?? "") : ""}
      type={kind} step={kind === "number" && !objectCount ? "any" : undefined}
      min={objectCount ? 0 : undefined} max={objectCount ? 64 : undefined} maxLength={128} required={!optional} />}
  </Field>;
}

function readValue(raw: string, kind: ValueKind): Scalar {
  if (kind === "number") return Number(raw);
  if (kind === "boolean") return raw === "true";
  return raw;
}

async function request<T>(path = "", init?: RequestInit): Promise<T> {
  const response = await fetch(`${api}/automations${path}`, { cache: "no-store", ...init });
  if (!response.ok) {
    const error: Status = response.status === 409 ? "conflict" : response.status === 422 ? "invalid" : "failed";
    throw error;
  }
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

function send(method: string, body?: unknown): RequestInit {
  return body === undefined ? { method } : {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
}

function status(error: unknown): Status {
  return error === "conflict" || error === "invalid" ? error : "failed";
}

function ruleId() {
  const nonce = crypto.getRandomValues(new Uint32Array(2));
  return `rule_${nonce[0].toString(36)}${nonce[1].toString(36)}`;
}

function RuleEditor({ rule, purifier, capabilities, copy, language, save, close, pending }: {
  rule?: Rule; purifier?: Device; capabilities: Capabilities; copy: Copy; language: string;
  save: (payload: Rule) => void; close: () => void; pending: boolean;
}) {
  const initialTrigger = rule?.trigger;
  const initialAction = rule?.action;
  const [triggerType, setTrigger] = useState(initialTrigger?.type ?? "rpm_fall");
  const [actionType, setAction] = useState(initialAction?.type ?? "purifier_boost");
  const [deviceId, setDeviceId] = useState(purifier?.id ?? initialTrigger?.device_id ?? "");
  const [kind, setKind] = useState(valueKind(initialTrigger?.type === "state_change" ? initialTrigger.to : undefined));
  const [previousKind, setPreviousKind] = useState(valueKind(initialTrigger?.type === "state_change" ? initialTrigger.from_value ?? initialTrigger.to : undefined));
  const [error, setError] = useState<Status>();
  const device = capabilities.devices.find(item => item.id === deviceId);
  const usesRpm = triggerType === "rpm_fall";
  const boost = usesRpm && actionType === "purifier_boost";
  const rpm = initialTrigger?.type === "rpm_fall" ? initialTrigger : undefined;
  const transition = initialTrigger?.type === "state_change" ? initialTrigger : undefined;
  const [capability, setCapability] = useState(transition?.capability ?? "");
  const vision = !usesRpm && deviceId.startsWith("vision.") && capability.startsWith("vision.");
  const objectCount = vision && capability === "vision.objects";
  const visionKind = objectCount ? "number" : "boolean";
  const targetKind = vision ? visionKind : kind;
  const fromKind = vision ? visionKind : previousKind;
  const labels: Record<string, string> = copy.visionLabels;
  const signalName = (id: string) => capabilities.vision_labels?.[id]?.[language.slice(0, 2)] ?? labels[id] ?? id;
  const originalBoost = initialAction?.type === "purifier_boost" ? initialAction : undefined;
  const maxDuration = purifier?.boost_supervised && !canEnableBoost(purifier) ? 299 : 300;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const get = (name: string) => {
      const field = form.elements.namedItem(name);
      return field && "value" in field && typeof field.value === "string" ? field.value : "";
    };
    const max_age_seconds = Number(get("maxAge"));
    const from = get("from");
    const trigger: Rule["trigger"] = usesRpm ? {
      type: "rpm_fall", device_id: deviceId, high: Number(get("high")), low: Number(get("low")),
      stable_seconds: Number(get("stable")), max_age_seconds,
    } : {
      type: "state_change", device_id: deviceId, capability: get("capability"),
      to: readValue(get("to"), targetKind), from_value: from === "" ? null : readValue(from, fromKind), max_age_seconds,
    };
    if (trigger.type === "rpm_fall" && trigger.low >= trigger.high) {
      setError("badThresholds");
      return;
    }
    const name = get("name").trim();
    if (!name) {
      setError("invalid");
      return;
    }
    setError(undefined);
    save({
      id: rule?.id ?? ruleId(), revision: rule?.revision ?? 1, name, enabled: rule?.enabled ?? false, trigger,
      action: boost ? { type: "purifier_boost", device_id: deviceId, level: Number(get("level")),
        duration_seconds: Number(get("duration")) } : { type: "scene", scene_id: get("scene") },
    });
  }

  return <form onSubmit={submit} className={cardClass}>
    <h3 className="font-semibold">{rule ? copy.edit : purifier ? copy.configure : copy.add}</h3>
    <Field label={copy.name}><input className={inputClass} name="name" defaultValue={rule?.name ?? (purifier ? copy.boost : undefined)} maxLength={100} required /></Field>
    <fieldset className="grid gap-3 sm:grid-cols-2" disabled={pending}>
      <legend className="mb-2 font-medium">{copy.trigger}</legend>
      {!purifier && <>
      <Field label={copy.trigger}><select className={inputClass} value={triggerType} onChange={(event) => {
        setTrigger(event.target.value as Rule["trigger"]["type"]);
        setDeviceId("");
        setCapability("");
      }}>
        <option value="rpm_fall">{copy.rpmFall}</option><option value="state_change">{copy.stateChange}</option>
      </select></Field>
      <Field label={copy.device}><select className={inputClass} value={deviceId} required onChange={event => { setDeviceId(event.target.value); setCapability(""); }}>
        <Options choose={copy.choose} items={capabilities.devices.filter(item => usesRpm ? item.capabilities.includes("purifier.rpm") : item.capabilities.length > 0)} />
      </select></Field>
      </>}
      {usesRpm ? <>
        <p className="text-sm text-theme-secondary sm:col-span-2">{copy.autoFall}</p>
        <NumberField label={copy.high} name="high" min={1} max={20000} value={rpm?.high} />
        <NumberField label={copy.low} name="low" min={0} max={20000} value={rpm?.low} />
        <NumberField label={copy.stable} name="stable" min={0} max={60} value={rpm?.stable_seconds ?? 5} step="any" />
      </> : <>
        <Field label={copy.capability}><select className={inputClass} name="capability" required key={deviceId}
          value={capability} onChange={event => setCapability(event.target.value)}>
          <Options choose={copy.choose} items={(device?.capabilities ?? []).map(name => ({id: name, name: signalName(name)}))} />
        </select></Field>
        {deviceId.startsWith("vision.") && <p className="text-sm text-theme-secondary sm:col-span-2">{copy.visionHelp}</p>}
        {!vision && <Field label={copy.valueType}><select className={inputClass} value={kind} onChange={event => setKind(event.target.value as ValueKind)}>
          <option value="text">{copy.text}</option><option value="number">{copy.number}</option><option value="boolean">{copy.boolean}</option>
        </select></Field>}
        <ValueField key={`to-${targetKind}-${capability}`} label={copy.value} name="to" kind={targetKind}
          objectCount={objectCount} value={transition?.to} copy={copy} />
        {!vision && <Field label={copy.previousType}><select className={inputClass} value={previousKind}
          onChange={event => setPreviousKind(event.target.value as ValueKind)}>
          <option value="text">{copy.text}</option><option value="number">{copy.number}</option><option value="boolean">{copy.boolean}</option>
        </select></Field>}
        <ValueField key={`from-${fromKind}-${capability}`} label={copy.previous} name="from" kind={fromKind}
          objectCount={objectCount} value={transition?.from_value} copy={copy} optional />
      </>}
      <NumberField label={copy.maxAge} name="maxAge" min={1} max={300} value={initialTrigger?.max_age_seconds ?? 20} />
    </fieldset>
    <fieldset className="grid gap-3 sm:grid-cols-2" disabled={pending}>
      <legend className="mb-2 font-medium">{copy.action}</legend>
      {usesRpm && !purifier && <Field label={copy.action}><select className={inputClass} value={actionType}
        onChange={event => setAction(event.target.value as Rule["action"]["type"])}>
        <option value="purifier_boost">{copy.boost}</option><option value="scene">{copy.scene}</option>
      </select></Field>}
      {boost ? <>
        <NumberField label={copy.level} name="level" min={0} max={14} value={originalBoost?.level ?? 14} />
        <NumberField label={copy.duration} name="duration" min={1} max={maxDuration} value={originalBoost?.duration_seconds ?? 60} />
        {device && !canEnableBoost(device) && <p className="text-sm text-theme-secondary sm:col-span-2">{copy.unsupported}</p>}
      </> : <Field label={copy.sceneName}><select className={inputClass} name="scene" required
        defaultValue={initialAction?.type === "scene" ? initialAction.scene_id : ""}>
        <Options choose={copy.choose} items={capabilities.scenes} />
      </select></Field>}
    </fieldset>
    {error && <p role="alert">{copy[error]}</p>}
    <div className="flex flex-wrap gap-2">
      <Button type="submit" disabled={pending || Boolean(rule?.enabled && boost && !canEnableBoost(device))}>{copy.save}</Button>
      <Button type="button" variant="outline" disabled={pending} onClick={close}>{copy.cancel}</Button>
    </div>
  </form>;
}

function RunPanel({ rule, copy, language, close }: {
  rule: Rule; copy: Copy; language: string; close: () => void;
}) {
  const endpoint = `/${encodeURIComponent(rule.id)}`;
  const [runs, setRuns] = useState<Run[]>();
  const [runsError, setRunsError] = useState<Status>();
  const [refresh, setRefresh] = useState(0);
  const [samples, setSamples] = useState("");
  const [result, setResult] = useState<Decision>();
  const [simulationError, setSimulationError] = useState<Status>();
  const [pending, setPending] = useState(false);
  const reasonLocale = language === "pl" ? 0 : language === "de" ? 2 : 1;
  const date = new Intl.DateTimeFormat(language, {dateStyle: "medium", timeStyle: "medium"});
  const formatDate = (value: string) => date.format(new Date(value));
  const decodeReason = (reason: string) => reasonText[reason]?.[reasonLocale] ?? reason;

  useEffect(() => {
    const abort = new AbortController();
    request<Run[]>(endpoint + "/runs", { signal: abort.signal }).then(
      result => { if (!abort.signal.aborted) setRuns(result); },
      reason => { if (!abort.signal.aborted) setRunsError(status(reason)); },
    );
    return () => abort.abort();
  }, [endpoint, refresh]);

  async function simulate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    let observations: unknown;
    if (samples.trim()) {
      try {
        observations = JSON.parse(samples);
        if (!Array.isArray(observations) || observations.length === 0 || observations.length > 120) throw new Error();
      } catch {
        setResult(undefined);
        setSimulationError("invalidSamples");
        return;
      }
    }
    setPending(true);
    setResult(undefined);
    setSimulationError(undefined);
    try {
      const outcome = await request<Simulation>(endpoint + "/simulate", send("POST", observations ? { observations } : {}));
      setResult(outcome.decision);
    } catch (reason) {
      setSimulationError(status(reason));
    } finally {
      setPending(false);
    }
  }

  return <section className={cardClass} aria-label={rule.name}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-semibold">{rule.name}</h3>
      <Button type="button" variant="outline" onClick={close}>{copy.close}</Button>
    </div>
    <div className="flex flex-wrap items-center gap-2">
      <h4 className="font-medium">{copy.runs}</h4>
      <Button type="button" size="sm" variant="outline" onClick={() => {
        setRuns(undefined);
        setRunsError(undefined);
        setRefresh(value => value + 1);
      }}>{copy.refresh}</Button>
    </div>
    {runsError ? <p role="alert">{copy[runsError]}</p> :
      runs === undefined ? <p role="status">{copy.loading}</p> :
      runs.length === 0 ? <p>{copy.noRuns}</p> :
      <ol className="space-y-2">{runs.map(run => <li key={run.id} className="rounded border border-theme px-3 py-2 text-sm">
        <p className="font-medium">{copy[runStatus[run.status]] ?? run.status} · <time dateTime={run.started_at}>{formatDate(run.started_at)}</time></p>
        <p>{decodeReason(run.reason)}{run.confirmed === true && ` · ${copy.confirmed}`}{run.confirmed === false && ` · ${copy.unconfirmed}`}</p>
        {run.deadline && <p>{copy.until} · <time dateTime={run.deadline}>{formatDate(run.deadline)}</time></p>}
        {run.error && <p>{decodeReason(run.error)}</p>}
      </li>)}</ol>}
    <form onSubmit={simulate} className="space-y-2">
      <h4 className="font-medium">{copy.simulation}</h4>
      <Field label={copy.samples}>
        <textarea value={samples} onChange={event => setSamples(event.target.value)}
          className="w-full rounded-md border border-theme bg-theme-surface p-2 text-sm font-mono" rows={3}
          spellCheck={false} aria-describedby="smart-home-simulation-help" />
      </Field>
      <p className="text-sm text-theme-secondary" id="smart-home-simulation-help">{copy.sampleHelp}</p>
      <Button type="submit" variant="outline" disabled={pending}>{pending ? copy.loading : copy.simulate}</Button>
      {simulationError && <p role="alert">{copy[simulationError]}</p>}
      {result && <p role="status">{result.triggered ? copy.triggered : copy.notTriggered} · {decodeReason(result.reason)}
        {result.observed_at && <> · <time dateTime={result.observed_at}>{formatDate(result.observed_at)}</time></>}
      </p>}
    </form>
  </section>;
}

function RuleExecution({ feed, serverNow, rule, ready, copy, language }: {
  feed: ExecutionFeed | null | undefined; serverNow: number; rule: Rule;
  ready: boolean; copy: Copy; language: string;
}) {
  const run = feed?.runs.find(item => item.rule_id === rule.id);
  const boosting = run?.status === "boosting";
  const restoring = run?.status === "restoring";
  const deadline = boosting || restoring ? run.deadline : null;
  const seconds = boosting && deadline ? Math.max(0, Math.ceil((Date.parse(deadline) - serverNow) / 1000)) : null;
  let phase = ready ? copy.waiting : copy.inactive;
  let last: string | undefined;
  if (!feed) {
    phase = feed === null ? copy.executionUnavailable : copy.loading;
  } else if (restoring) {
    phase = run.confirmation_delayed ? copy.retryingAuto : copy.restoringAuto;
  } else if (boosting && seconds === 0) {
    phase = copy.awaitingAuto;
  } else if (run?.status === "pending" || run?.status === "applying" || boosting) {
    phase = copy[runStatus[run.status]];
  } else if (run) {
    last = run.restored ? copy.autoConfirmed : copy[runStatus[run.status]];
  }

  return <dl className="flex flex-wrap gap-x-6 gap-y-2 rounded-md border border-theme p-3 text-sm">
    <div>
      <dt className="text-theme-secondary">{copy.execution}</dt>
      <dd role="status" className="font-medium">{phase}</dd>
    </div>
    {seconds !== null && <div>
      <dt className="text-theme-secondary">{copy.autoCountdown}</dt>
      <dd role="timer" aria-label={copy.autoCountdown} className="font-medium tabular-nums">{seconds} {copy.seconds}</dd>
    </div>}
    {deadline && <div>
      <dt className="text-theme-secondary">{copy.autoDeadline}</dt>
      <dd><time dateTime={deadline}>{new Date(deadline).toLocaleString(language, {
        dateStyle: "medium", timeStyle: "medium",
      })}</time></dd>
    </div>}
    {last && <div>
      <dt className="text-theme-secondary">{copy.lastExecution}</dt>
      <dd>{last}</dd>
    </div>}
  </dl>;
}

export function Automations({ language }: { language: string }) {
  const copy = automationCopy(language);
  const [rules, setRules] = useState<Rule[]>();
  const [capabilities, setCapabilities] = useState<Capabilities>();
  const [editor, setEditor] = useState<EditorSelection>();
  const [inspected, setInspected] = useState<string>();
  const [deleteId, setDeleteId] = useState<string>();
  const [supervised, setSupervised] = useState<Record<string, string>>({});
  const [executionFeed, setExecutionFeed] = useState<ExecutionFeed | null>();
  const [clock, setClock] = useState(0);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<Status>();
  const [refresh, setRefresh] = useState(0);
  const inspectedRule = rules?.find(rule => rule.id === inspected);
  const purifiers = capabilities?.devices.filter(device =>
    device.capabilities.includes("purifier.mode") || device.capabilities.includes("purifier.rpm")) ?? [];
  const purifierRules = rules?.filter(rule => rule.action.type === "purifier_boost" &&
    purifiers.some(device => device.id === rule.trigger.device_id)) ?? [];
  const otherRules = rules?.filter(rule => !purifierRules.includes(rule)) ?? [];

  const forgetSupervision = useCallback((ruleId: string) => {
    setSupervised(current => {
      if (!(ruleId in current)) return current;
      const next = { ...current };
      delete next[ruleId];
      return next;
    });
  }, []);

  useEffect(() => {
    const abort = new AbortController();
    const init = { signal: abort.signal };
    request<Rule[]>("", init).then(
      result => { if (!abort.signal.aborted) setRules(result); },
      reason => { if (!abort.signal.aborted) setError(status(reason)); },
    );
    request<Capabilities>("/capabilities", init).then(
      result => { if (!abort.signal.aborted) setCapabilities(result); },
      reason => { if (!abort.signal.aborted) setError(status(reason)); },
    );
    return () => abort.abort();
  }, [refresh]);

  async function mutate(rule: Rule, method: "POST" | "PUT" | "DELETE") {
    setPending(true);
    setError(undefined);
    const endpoint = `/${encodeURIComponent(rule.id)}`;
    try {
      if (method === "DELETE") {
        await request(`${endpoint}?revision=${rule.revision}`, send(method));
        setRules(items => items?.filter(item => item.id !== rule.id));
      } else {
        const saved = await request<Rule>(method === "POST" ? "" : endpoint, send(method, rule));
        setRules(items => method === "POST" ? [...(items ?? []), saved] : items?.map(item => item.id === rule.id ? saved : item));
      }
      forgetSupervision(rule.id);
      setEditor(undefined);
      setDeleteId(undefined);
    } catch (reason) {
      setError(status(reason));
    } finally {
      setPending(false);
    }
  }

  useEffect(() => {
    const abort = new AbortController();
    const eligible = rules?.filter(rule => !rule.enabled && rule.action.type === "purifier_boost" &&
      capabilities?.devices.some(device => device.id === rule.trigger.device_id && device.boost_supervised)) ?? [];
    for (const rule of eligible) {
      void request<{ expires_at: string | null }>(`/${encodeURIComponent(rule.id)}/supervise`, { signal: abort.signal })
        .then(({ expires_at }) => {
          if (abort.signal.aborted) return;
          if (expires_at) setSupervised(current => ({ ...current, [rule.id]: expires_at }));
          else forgetSupervision(rule.id);
        }, () => {});
    }
    return () => abort.abort();
  }, [rules, capabilities, forgetSupervision]);

  useEffect(() => {
    if (typeof EventSource === "undefined") {
      setExecutionFeed(null);
      return;
    }
    const stream = new EventSource(api + "/automations/events");
    stream.onmessage = event => {
      const { server_time, runs } = JSON.parse(event.data) as ExecutionSnapshot;
      const received = Date.now();
      setClock(received);
      setExecutionFeed({ offset: Date.parse(server_time) - received, runs });
    };
    stream.onerror = () => setExecutionFeed(null);
    return () => stream.close();
  }, [refresh]);

  useEffect(() => {
    // One browser timeout updates every visible countdown and expires supervised tests.
    const nextLease = Math.min(...Object.values(supervised).map(value => Date.parse(value)));
    let nextWake = nextLease;
    for (const run of executionFeed?.runs ?? []) {
      if (run.status !== "boosting" || !run.deadline || !executionFeed) continue;
      const remaining = Date.parse(run.deadline) - (clock + executionFeed.offset);
      if (remaining > 0) nextWake = Math.min(nextWake, clock + (remaining % 1000 || 1000));
    }
    if (!Number.isFinite(nextWake)) return;
    const timer = window.setTimeout(() => {
      const now = Date.now();
      setClock(now);
      if (nextLease <= now) {
        setSupervised(current => Object.fromEntries(Object.entries(current).filter(([, until]) => Date.parse(until) > now)));
      }
    }, Math.max(0, nextWake - Date.now()));
    return () => window.clearTimeout(timer);
  }, [clock, executionFeed, supervised]);

  async function supervise(rule: Rule, open: boolean) {
    setPending(true);
    setError(undefined);
    try {
      const endpoint = `/${encodeURIComponent(rule.id)}/supervise`;
      if (open) {
        const { expires_at } = await request<{ expires_at: string }>(endpoint, send("POST"));
        setSupervised(current => ({ ...current, [rule.id]: expires_at }));
      } else {
        await request(endpoint, send("DELETE"));
        forgetSupervision(rule.id);
      }
    } catch (reason) {
      setError(status(reason));
    } finally {
      setPending(false);
    }
  }

  function openEditor(selection: EditorSelection) {
    setEditor(selection);
    setInspected(undefined);
    setDeleteId(undefined);
    setError(undefined);
  }

  function renderEditor() {
    if (!editor || !capabilities) return null;
    const { rule, purifier } = editor;
    return <RuleEditor key={rule?.id ?? purifier?.id ?? "new"} rule={rule} purifier={purifier}
      capabilities={capabilities} copy={copy} language={language} pending={pending}
      save={payload => void mutate(payload, rule ? "PUT" : "POST")} close={() => setEditor(undefined)} />;
  }

  function renderRule(rule: Rule, purifier?: Device) {
    const device = purifier ?? capabilities?.devices.find(item => item.id === rule.trigger.device_id);
    const boost = rule.action.type === "purifier_boost" ? rule.action : undefined;
    const sceneId = rule.action.type === "scene" ? rule.action.scene_id : undefined;
    const scene = capabilities?.scenes.find(item => item.id === sceneId);
    const unsafe = Boolean(boost && !canEnableBoost(device));
    const windowEnds = supervised[rule.id];
    const canSupervise = Boolean(boost && device?.boost_supervised && !rule.enabled);
    const testTooLong = Boolean(boost && boost.duration_seconds >= 300);
    const hintId = `automation-${rule.id}-activation`;
    const Heading = purifier ? "h4" : "h3";

    return <li key={rule.id} className={purifier ? "min-w-0 space-y-3 border-t border-theme pt-3" : cardClass}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Heading className="min-w-0 break-words font-semibold">{rule.name}</Heading>
        <div className="flex items-center gap-2">
          <span className="text-sm text-theme-secondary">
            {rule.enabled ? copy.enabled : windowEnds ? copy.supervisedState : copy.disabled}
          </span>
          <Switch checked={rule.enabled} aria-label={`${copy.ruleSwitch} · ${rule.name}`}
            aria-describedby={unsafe && capabilities ? hintId : undefined}
            disabled={pending || (!rule.enabled && unsafe)}
            onCheckedChange={enabled => void mutate({ ...rule, enabled }, "PUT")} />
        </div>
      </div>
      {purifier && boost && rule.trigger.type === "rpm_fall" ?
        <dl className="grid gap-3 text-sm sm:grid-cols-[minmax(0,2fr)_1fr_1fr]">
          <div className="min-w-0 rounded-md border border-theme p-3">
            <dt className="text-theme-secondary">{copy.trigger}</dt>
            <dd>{copy.autoFall}</dd>
            <dd>≥ {rule.trigger.high} → ≤ {rule.trigger.low} {copy.rpmUnit} · {rule.trigger.stable_seconds} {copy.seconds}</dd>
          </div>
          <div className="rounded-md border border-theme p-3">
            <dt className="text-theme-secondary">{copy.extraTime}</dt>
            <dd className="font-medium">{boost.duration_seconds} {copy.seconds}</dd>
          </div>
          <div className="rounded-md border border-theme p-3">
            <dt className="text-theme-secondary">{copy.level}</dt>
            <dd className="font-medium">{boost.level}</dd>
          </div>
        </dl> : <p className="text-sm text-theme-secondary">
          {rule.trigger.type === "rpm_fall" ? copy.rpmFall : copy.stateChange}
          {device && ` · ${device.name}`} · {boost ? `${copy.boost} (${boost.duration_seconds} ${copy.seconds})` : scene?.name ?? copy.scene}
        </p>}
      {boost && <RuleExecution feed={executionFeed} serverNow={clock + (executionFeed?.offset ?? 0)}
        ready={rule.enabled || Boolean(windowEnds)} rule={rule} copy={copy} language={language} />}
      {purifier && boost && <p className="text-sm text-theme-secondary">{device?.boost_venom_timer ? copy.venomTimer : copy.afterBoost}</p>}
      {unsafe && capabilities && <p id={hintId} className="text-sm text-theme-secondary">{copy.unsupported}</p>}
      {canSupervise && testTooLong && <p className="text-sm text-theme-secondary">{copy.durationForTest}</p>}
      <div className="flex flex-wrap gap-2">
        {canSupervise && <Button type="button" size="sm" variant="outline" disabled={pending || (!windowEnds && testTooLong)}
          onClick={() => void supervise(rule, !windowEnds)}>{windowEnds ? copy.stop : copy.supervise}</Button>}
        <Button type="button" size="sm" variant="outline" disabled={pending || !capabilities}
          onClick={() => openEditor({ rule, purifier })}>{copy.edit}</Button>
        <Button type="button" size="sm" variant="outline" disabled={pending}
          onClick={() => {setInspected(rule.id); setEditor(undefined); setDeleteId(undefined);}}>{copy.inspect}</Button>
        <Button type="button" size="sm" variant="ghost" disabled={pending}
          onClick={() => setDeleteId(rule.id)}>{copy.remove}</Button>
      </div>
      {windowEnds && !rule.enabled && <p role="status">{copy.supervised}{" "}
        <time dateTime={windowEnds}>{new Date(windowEnds).toLocaleTimeString(language)}</time>.
      </p>}
      {deleteId === rule.id && <div className="space-y-2 rounded border border-theme p-2">
        <p>{copy.confirmDelete}</p>
        <div className="flex gap-2">
          <Button type="button" size="sm" disabled={pending} onClick={() => void mutate(rule, "DELETE")}>{copy.remove}</Button>
          <Button type="button" size="sm" variant="outline" disabled={pending} onClick={() => setDeleteId(undefined)}>{copy.cancel}</Button>
        </div>
      </div>}
    </li>;
  }

  if ((!rules || !capabilities) && !error) return <PanelPlaceholder />;
  return <div data-smart-life-body className="space-y-3 pt-3">
    <div className="flex flex-wrap gap-2">
      <Button type="button" disabled={pending || !capabilities || !rules}
        onClick={() => openEditor({})}>{copy.add}</Button>
      <Button type="button" variant="outline" disabled={pending} onClick={() => {
        setEditor(undefined); setError(undefined); setRefresh(value => value + 1);
      }}>{copy.refresh}</Button>
    </div>
    {error && <p role="alert">{copy[error]}</p>}
    {editor && !editor.purifier && renderEditor()}
    {rules && purifiers.map(device => {
      const deviceRules = purifierRules.filter(rule => rule.trigger.device_id === device.id);
      const configure = device.capabilities.includes("purifier.rpm");
      return <section key={device.id} className={cardClass} aria-labelledby={`automation-device-${device.id}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 id={`automation-device-${device.id}`} className="flex min-w-0 items-center gap-2 font-semibold">
            <Fan size={18} className="shrink-0" aria-hidden="true" />
            <span className="break-words">{device.name}</span>
          </h3>
          {deviceRules.length === 0 && configure && <Button type="button" size="sm" variant="outline" disabled={pending}
            onClick={() => openEditor({ purifier: device })}>{copy.configure}</Button>}
        </div>
        {deviceRules.length > 0 ?
          <ul className="space-y-3">{deviceRules.map(rule => renderRule(rule, device))}</ul> :
          <p className="text-sm text-theme-secondary">{configure ? copy.noRule : copy.noRpm}</p>}
        {editor?.purifier?.id === device.id && renderEditor()}
      </section>;
    })}
    {rules?.length === 0 && purifiers.length === 0 && <p>{copy.empty}</p>}
    {otherRules.length > 0 && <ul className="grid gap-3 lg:grid-cols-2">{otherRules.map(rule => renderRule(rule))}</ul>}
    {inspectedRule && <RunPanel key={`${inspectedRule.id}-${inspectedRule.revision}`} rule={inspectedRule} copy={copy}
      language={language} close={() => setInspected(undefined)} />}
  </div>;
}
