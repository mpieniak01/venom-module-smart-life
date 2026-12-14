"use client";

import { ChevronDown, Lightbulb, Play, RefreshCw } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { useLanguage } from "@/lib/i18n";

import { api, type DetailsCopy } from "./devices";

type SceneLight = {
  entity_id: string;
  name: string;
  state: "on" | "off";
  brightness_pct: number | null;
  brightness?: number | null;
  color_temp_kelvin: number | null;
};

type Scene = {
  id: string;
  name: string;
  available: boolean;
  revision?: number;
  editable?: boolean;
  description?: string | null;
  lights?: SceneLight[];
};

const sceneEditorCopy = {
  pl: {
    create: "Nowa scena", edit: "Edytuj scenę", remove: "Usuń scenę", removeConfirm: "Czy usunąć tę scenę?",
    name: "Nazwa sceny", description: "Opis", lights: "Ustawienia świateł", power: "Stan po uruchomieniu",
    save: "Zapisz", cancel: "Anuluj", saving: "Zapisywanie…", saved: "Zapisano scenę.", removed: "Usunięto scenę.",
    failed: "Nie udało się zapisać zmiany.", conflict: "Scena ma nowszą wersję lub ta nazwa jest już używana.",
    reload: "Odśwież i otwórz scenę ponownie.", capabilitiesError: "Nie udało się odczytać możliwości świateł.",
    noLights: "Dodaj co najmniej jedno światło.", confirmed: "Ustawienia sceny potwierdzone.",
    unconfirmed: "Polecenie przyjęte. Nie wszystkie ustawienia zostały potwierdzone.",
  },
  en: {
    create: "New scene", edit: "Edit scene", remove: "Delete scene", removeConfirm: "Delete this scene?",
    name: "Scene name", description: "Description", lights: "Light settings", power: "State after activation",
    save: "Save", cancel: "Cancel", saving: "Saving…", saved: "Scene saved.", removed: "Scene deleted.",
    failed: "The change could not be saved.", conflict: "This scene has a newer revision or the name is already in use.",
    reload: "Refresh and reopen the scene.", capabilitiesError: "Could not load light capabilities.",
    noLights: "Add at least one light.", confirmed: "Scene settings confirmed.",
    unconfirmed: "Command accepted. Some settings were not confirmed.",
  },
  de: {
    create: "Neue Szene", edit: "Szene bearbeiten", remove: "Szene löschen", removeConfirm: "Diese Szene löschen?",
    name: "Szenenname", description: "Beschreibung", lights: "Lichteinstellungen", power: "Zustand nach Aktivierung",
    save: "Speichern", cancel: "Abbrechen", saving: "Wird gespeichert…", saved: "Szene gespeichert.", removed: "Szene gelöscht.",
    failed: "Die Änderung konnte nicht gespeichert werden.", conflict: "Die Szene hat eine neuere Version oder der Name ist bereits belegt.",
    reload: "Aktualisiere die Ansicht und öffne die Szene erneut.", capabilitiesError: "Die Lichtfunktionen konnten nicht geladen werden.",
    noLights: "Füge mindestens ein Licht hinzu.", confirmed: "Szeneneinstellungen bestätigt.",
    unconfirmed: "Befehl angenommen. Einige Einstellungen wurden nicht bestätigt.",
  },
};

type EditorCopy = (typeof sceneEditorCopy)[keyof typeof sceneEditorCopy];
type LightCapability = { entity_id: string; name: string; brightness: boolean; color_temperature: boolean };
type LightSetting = { state: "on" | "off"; brightness?: number; color_temp_kelvin?: number };
type SceneDraft = { name: string; description: string; lights: Record<string, LightSetting> };
type EditorResult = "saved" | "removed" | "failed" | "conflict";

function initialLights(scene?: Scene): Record<string, LightSetting> {
  return Object.fromEntries((scene?.lights ?? []).map(light => [light.entity_id, {
    state: light.state,
    brightness: light.brightness ?? (light.brightness_pct == null ? undefined : Math.round(light.brightness_pct * 255 / 100)),
    color_temp_kelvin: light.color_temp_kelvin ?? undefined,
  }]));
}

function sceneId(name: string) {
  const slug = name.toLowerCase().replaceAll("ł", "l").normalize("NFKD").replace(/\p{M}/gu, "")
    .replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  const nonce = crypto.getRandomValues(new Uint32Array(4));
  const suffix = Array.from(nonce, word => word.toString(16).padStart(8, "0")).join("");
  return (slug || "scene").slice(0, 60 - suffix.length - 1) + "_" + suffix;
}

function SceneEditor({ scene, labels, copy, close, complete }: {
  scene?: Scene; labels: EditorCopy; copy: DetailsCopy; close: () => void;
  complete: (result: "saved" | "removed") => void;
}) {
  const [capabilities, setCapabilities] = useState<LightCapability[]>();
  const [unavailable, setUnavailable] = useState(false);
  const [draft, setDraft] = useState<SceneDraft>({
    name: scene?.name ?? "", description: scene?.description ?? "", lights: initialLights(scene),
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<EditorResult>();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const heading = useId();

  useEffect(() => {
    const controller = new AbortController();
    void fetch(api + "/scenes/capabilities", { cache: "no-store", signal: controller.signal }).then(async response => {
      if (!response.ok) throw new Error("Scene capabilities request failed");
      const lights: LightCapability[] = await response.json();
      if (!controller.signal.aborted) setCapabilities(lights);
    }).catch(() => {
      if (!controller.signal.aborted) setUnavailable(true);
    });
    return () => controller.abort();
  }, []);

  function changeLight(id: string, setting?: LightSetting) {
    setDraft(current => {
      const lights = { ...current.lights };
      if (setting) lights[id] = setting;
      else delete lights[id];
      return { ...current, lights };
    });
  }

  async function persist(remove = false) {
    const name = draft.name.trim();
    if (saving || (!remove && (!name || !Object.keys(draft.lights).length))) return;
    if (scene && scene.revision == null) return;
    const endpoint = api + "/scenes" + (scene ? "/" + encodeURIComponent(scene.id) : "");
    const payload = {
      name, description: draft.description.trim() || null, lights: draft.lights,
      ...(scene ? { revision: scene.revision } : { id: sceneId(name) }),
    };
    setSaving(true);
    setError(undefined);
    try {
      const response = remove && scene
        ? await fetch(endpoint + "?revision=" + scene.revision, { method: "DELETE" })
        : await fetch(endpoint, { method: scene ? "PUT" : "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload) });
      if (!response.ok) {
        setError(response.status === 409 ? "conflict" : "failed");
        return;
      }
      complete(remove ? "removed" : "saved");
    } catch {
      setError("failed");
    } finally {
      setSaving(false);
      setConfirmDelete(false);
    }
  }

  const options = new Map((capabilities ?? []).map(light => [light.entity_id, light]));
  for (const light of scene?.lights ?? []) {
    if (!options.has(light.entity_id)) {
      options.set(light.entity_id, { entity_id: light.entity_id, name: light.name,
        brightness: light.brightness_pct != null || light.brightness != null,
        color_temperature: light.color_temp_kelvin != null });
    }
  }
  const inputStyle = "min-h-11 w-full rounded-md border border-theme bg-theme-surface px-2 text-theme-primary";
  const canSave = Boolean(capabilities && draft.name.trim() && Object.keys(draft.lights).length);
  return (
    <form className="space-y-4 rounded-xl border border-theme bg-theme-surface p-3 sm:p-4"
      aria-labelledby={heading} onSubmit={event => { event.preventDefault(); void persist(); }}>
      <h2 className="font-semibold text-theme-primary" id={heading}>{scene ? labels.edit : labels.create}</h2>
      <fieldset disabled={saving} className="min-w-0 space-y-3">
        <label className="block space-y-1">
          <span>{labels.name}</span>
          <input className={inputStyle} value={draft.name} required maxLength={100}
            onChange={event => setDraft({ ...draft, name: event.target.value })} />
        </label>
        <label className="block space-y-1">
          <span>{labels.description}</span>
          <textarea className={inputStyle + " py-2"} value={draft.description} maxLength={240}
            onChange={event => setDraft({ ...draft, description: event.target.value })} />
        </label>
        <fieldset className="min-w-0 space-y-2">
          <legend className="font-medium">{labels.lights}</legend>
          {unavailable && <p role="alert">{labels.capabilitiesError}</p>}
          {!capabilities && !unavailable && <p role="status">{copy.scenes.loading}</p>}
          {[...options.values()].map(({ entity_id: id, name, brightness, color_temperature }) => {
            const setting = draft.lights[id];
            return (
              <div key={id} className="space-y-2 rounded-lg border border-theme p-2">
                <label className="flex min-h-11 items-center gap-2">
                  <input type="checkbox" checked={Boolean(setting)}
                    onChange={event => changeLight(id, event.target.checked ? { state: "on" } : undefined)} />
                  <span>{name}</span>
                </label>
                {setting && (
                  <div className="grid gap-2 sm:grid-cols-3">
                    <label className="space-y-1">
                      <span>{labels.power}</span>
                      <select className={inputStyle} value={setting.state}
                        onChange={event => changeLight(id, event.target.value === "on" ? { ...setting, state: "on" } : { state: "off" })}>
                        <option value="on">{copy.scenes.on}</option>
                        <option value="off">{copy.scenes.off}</option>
                      </select>
                    </label>
                    {setting.state === "on" && (brightness || setting.brightness != null) && (
                      <label className="space-y-1">
                        <span>{copy.brightness} (%)</span>
                        <input type="number" min={1} max={100} className={inputStyle}
                          value={setting.brightness == null ? "" : Math.max(1, Math.round(setting.brightness * 100 / 255))}
                          onChange={event => changeLight(id, { ...setting,
                            brightness: event.target.value === "" ? undefined : Math.round(event.target.valueAsNumber * 255 / 100) })} />
                      </label>
                    )}
                    {setting.state === "on" && (color_temperature || setting.color_temp_kelvin != null) && (
                      <label className="space-y-1">
                        <span>{copy.temperature} (K)</span>
                        <input type="number" min={1} className={inputStyle} value={setting.color_temp_kelvin ?? ""}
                          onChange={event => changeLight(id, { ...setting,
                            color_temp_kelvin: event.target.value === "" ? undefined : event.target.valueAsNumber })} />
                      </label>
                    )}
                  </div>
                )}
              </div>
            );
          })}
          {capabilities && !Object.keys(draft.lights).length && <p className="text-sm text-theme-secondary">{labels.noLights}</p>}
        </fieldset>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" className="min-h-11" disabled={!canSave}>{saving ? labels.saving : labels.save}</Button>
          <Button type="button" className="min-h-11" variant="outline" onClick={close}>{labels.cancel}</Button>
          {scene && !confirmDelete && <Button type="button" className="min-h-11" variant="ghost"
            onClick={() => setConfirmDelete(true)}>{labels.remove}</Button>}
        </div>
        {confirmDelete && (
          <div className="flex flex-wrap items-center gap-2">
            <p>{labels.removeConfirm}</p>
            <Button type="button" className="min-h-11" variant="outline"
              onClick={() => void persist(true)}>{labels.remove}</Button>
            <Button type="button" className="min-h-11" variant="ghost"
              onClick={() => setConfirmDelete(false)}>{labels.cancel}</Button>
          </div>
        )}
      </fieldset>
      {error && <p role="alert">{labels[error]} {error === "conflict" && scene && labels.reload}</p>}
    </form>
  );
}


export function Scenes({ copy, offline, refresh }: {
  copy: DetailsCopy; offline: boolean; refresh: () => void;
}) {
  const [items, setItems] = useState<Scene[]>();
  const [loadState, setLoadState] = useState<"loading" | "ready" | "error">("loading");
  const [pending, setPending] = useState<string>();
  const [result, setResult] = useState<{ id: string; message: "actionError" | "accepted" | "confirmed" | "unconfirmed" }>();
  const [attempt, setAttempt] = useState(0);
  const [openScene, setOpenScene] = useState<string>();
  const previewPrefix = useId();
  const label = copy.scenes;
  const { language } = useLanguage();
  const labels = sceneEditorCopy[language as keyof typeof sceneEditorCopy] ?? sceneEditorCopy.en;
  const [editor, setEditor] = useState<{ scene?: Scene }>();
  const [editResult, setEditResult] = useState<"saved" | "removed">();

  function reload() {
    setLoadState("loading");
    setAttempt(value => value + 1);
  }

  function edit(scene?: Scene) {
    setEditResult(undefined);
    setEditor({ scene });
  }

  function editComplete(message: "saved" | "removed") {
    setEditor(undefined);
    setEditResult(message);
    reload();
  }

  useEffect(() => {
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
  }, [attempt, offline]);

  async function activate(scene: Scene) {
    setPending(scene.id);
    setResult(undefined);
    try {
      const response = await fetch(api + "/scenes/" + encodeURIComponent(scene.id) + "/activate", {
        method: "POST",
      });
      if (!response.ok) throw new Error("Scene activation failed");
      const outcome: { confirmed?: boolean } = await response.json();
      const message = outcome.confirmed == null ? "accepted" : outcome.confirmed ? "confirmed" : "unconfirmed";
      setResult({ id: scene.id, message });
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
        <Button type="button" className="min-h-11" disabled={loadState !== "ready" || Boolean(editor || pending)}
          onClick={() => edit()}>{labels.create}</Button>
        <Button type="button" variant="outline" className="min-h-11"
          disabled={loadState === "loading" || Boolean(pending || editor)} onClick={reload}>

          <RefreshCw className="size-4" aria-hidden="true" />
          {label.refresh}
        </Button>
      </div>
      {offline && <p role="status">{copy.unavailable}</p>}
      {editResult && <p role="status">{labels[editResult]}</p>}
      {editor && (
        <SceneEditor scene={editor.scene} labels={labels} copy={copy}
          close={() => setEditor(undefined)} complete={editComplete} />
      )}
      {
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
                    disabled={offline || loadState !== "ready" || Boolean(pending || editor) || !scene.available}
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
                  <p role="status" className="ml-12 mt-1 text-sm text-theme-secondary">
                    {result.message === "confirmed" || result.message === "unconfirmed"
                      ? labels[result.message] : label[result.message]}
                  </p>
                )}
                <div id={previewId} hidden={!expanded}
                  className="ml-12 mt-2 space-y-3 rounded-xl border border-theme p-3 sm:p-4">
                  {scene.editable && scene.revision != null && <Button type="button" className="min-h-11" variant="outline"
                    disabled={Boolean(editor || pending) || loadState !== "ready"} onClick={() => edit(scene)}>
                    {labels.edit}
                  </Button>}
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
