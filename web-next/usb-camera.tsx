"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { VisionOverlay } from "@/lib/optional-modules/vision";

import { CameraTile, CameraZoom, ProviderPreview, VisionCameraLink } from "./camera-tile";
import { currentCameraSource, useCameraFeed, type CameraSourceState } from "./camera-source";

const copy = {
  pl: {
    title: "USB tej przeglądarki", managedTitle: "USB RGB / IR", connected: "Podłączona", disconnected: "Odłączona", unknown: "Stan nieznany", enabled: "Włączona", disabled: "Wyłączona", streaming: "Na żywo", noImage: "Brak obrazu", power: "Włącz kamerę", test: "Testuj obraz", endTest: "Zakończ test", detect: "Wykryj kamery", detecting: "Wykrywanie kamer…",
    browserAccess: "Zezwól na kamery przeglądarki", stale: "Stan nieaktualny", stopping: "Zatrzymywanie kamery",
    preview: "Podgląd na żywo", opening: "Otwieranie kamery…", retry: "Sprawdź ponownie",
    zoom: "Zoom cyfrowy", resetZoom: "Resetuj zoom",
    unavailable: "Dostęp do kamer wymaga localhost lub HTTPS.",
    denied: "Przeglądarka lub Windows odmówiły dostępu do kamery.",
    missing: "Nie znaleziono dostępnej kamery na tym komputerze.",
    failed: "Nie udało się otworzyć kamery. Może być używana przez inną aplikację.",
  },
  en: {
    title: "USB in this browser", managedTitle: "USB RGB / IR", connected: "Connected", disconnected: "Disconnected", unknown: "Unknown status", enabled: "Enabled", disabled: "Disabled", streaming: "Live", noImage: "No video", power: "Enable camera", test: "Test video", endTest: "End test", detect: "Detect cameras", detecting: "Detecting cameras…",
    browserAccess: "Allow browser cameras", stale: "Stale status", stopping: "Stopping camera",
    preview: "Live preview", opening: "Opening camera…", retry: "Check again",
    zoom: "Digital zoom", resetZoom: "Reset zoom",
    unavailable: "Camera access requires localhost or HTTPS.",
    denied: "The browser or Windows denied access to the camera.",
    missing: "No available camera was found on this computer.",
    failed: "The camera could not be opened. It may be in use by another application.",
  },
  de: {
    title: "USB in diesem Browser", managedTitle: "USB RGB / IR", connected: "Verbunden", disconnected: "Getrennt", unknown: "Zustand unbekannt", enabled: "Aktiviert", disabled: "Deaktiviert", streaming: "Live", noImage: "Kein Bild", power: "Kamera aktivieren", test: "Bild testen", endTest: "Test beenden", detect: "Kameras erkennen", detecting: "Kameras werden erkannt…",
    browserAccess: "Browser-Kameras erlauben", stale: "Veralteter Status", stopping: "Kamera wird gestoppt",
    preview: "Live-Vorschau", opening: "Kamera wird geöffnet…", retry: "Erneut prüfen",
    zoom: "Digitalzoom", resetZoom: "Zoom zurücksetzen",
    unavailable: "Kamerazugriff erfordert localhost oder HTTPS.",
    denied: "Der Browser oder Windows hat den Kamerazugriff verweigert.",
    missing: "Auf diesem Computer wurde keine verfügbare Kamera gefunden.",
    failed: "Die Kamera konnte nicht geöffnet werden. Möglicherweise nutzt sie eine andere Anwendung.",
  },
};

type Language = keyof typeof copy;
type CameraError = "unavailable" | "denied" | "missing" | "failed";

// These software cameras are registered on Windows even with no physical input connected.
const virtualCamera = /(?:\((?:Windows Virtual Camera|Wirtualny aparat fotograficzny systemu Windows|NVIDIA Broadcast)\)$|^Meta Quest(?: \d+S?| Pro)?$)/iu;

const cameraInventoryKey = "venom.smart-life.camera-names";

function rememberCameraNames(current: string[]): string[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(cameraInventoryKey) ?? "[]");
    const previous = Array.isArray(saved) ? saved.filter((name): name is string => typeof name === "string") : [];
    const known = [...new Set([...previous, ...current])];
    if (known.length !== previous.length) localStorage.setItem(cameraInventoryKey, JSON.stringify(known));
    return known;
  } catch {
    return current;
  }
}

function cameraError(problem: unknown): CameraError {
  const name = problem instanceof DOMException ? problem.name : "";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "missing";
  if (name === "NotAllowedError" || name === "SecurityError") return "denied";
  return "failed";
}

const managedUsbApi = "/api/vision/v1/usb-rgb-ir";
const managedUsbLabel = /0c45:6375/i;

export type ManagedUsbState = CameraSourceState & {
  connected?: boolean | null;
  requested_enabled?: boolean | null;
  capture_active?: boolean | null;
  legacy?: boolean;
  preview_rgb?: { width: number; height: number; fresh: boolean } | null;
};

function parseManagedUsb(value: unknown): ManagedUsbState | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const state = value as Partial<ManagedUsbState>;
  if (typeof state.available !== "boolean" && state.available !== null && typeof state.connected !== "boolean" && state.connected !== null) return null;
  return {
    available: state.available === undefined ? state.connected ?? null : state.available,
    enabled: state.enabled ?? null,
    streaming: state.streaming === true,
    frame_age_seconds: state.frame_age_seconds ?? null,
    preview_rgb: state.preview_rgb,
    reason: state.reason,
    requested_enabled: state.requested_enabled,
    capture_active: state.capture_active,
    legacy: !("enabled" in state && "streaming" in state),
  };
}

export function managedUsbStatus(state: ManagedUsbState, language: Language) {
  const t = copy[language];
  const availability = state.available === true ? t.connected : state.available === false ? t.disconnected : t.unknown;
  const power = state.reason === "stopping" ? t.stopping : state.enabled === true ? t.enabled : state.enabled === false ? t.disabled : t.unknown;
  return [availability, power, state.reason === "status_stale" ? t.stale : state.streaming ? t.streaming : state.enabled ? t.noImage : null]
    .filter(Boolean).join(" · ");
}

export function usePcCameras(enabled: boolean) {
  const feed = useCameraFeed(enabled, managedUsbApi + "/devices", managedUsbApi + "/ws", parseManagedUsb);
  const managed = { ...feed, state: feed.state && currentCameraSource(feed.state, feed.fresh) };
  const [cameras, setCameras] = useState<MediaDeviceInfo[]>([]);
  const [knownNames, setKnownNames] = useState<string[]>([]);
  const [detecting, setDetecting] = useState(false);
  const [unlabeled, setUnlabeled] = useState(false);
  const [error, setError] = useState<CameraError>();
  const requests = useRef({ inventory: 0, discovery: 0 });

  const refresh = useCallback(async () => {
    const request = ++requests.current.inventory;
    try {
      const inputs = await navigator.mediaDevices.enumerateDevices();
      // A placeholder without a name or ID cannot be opened as a specific camera.
      const cameras = inputs.filter(({ kind, deviceId, label }) => kind === "videoinput" && deviceId && label);
      if (request === requests.current.inventory) {
        setCameras(cameras);
        setUnlabeled(inputs.some(input => input.kind === "videoinput" && (!input.deviceId || !input.label)));
        setKnownNames(rememberCameraNames(cameras.map(camera => camera.label)));
      }
      return cameras;
    } catch (problem) {
      if (request === requests.current.inventory) {
        setCameras([]);
        setUnlabeled(false);
        setKnownNames(rememberCameraNames([]));
        setError(navigator.mediaDevices ? cameraError(problem) : "unavailable");
      }
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    const media = navigator.mediaDevices;
    const pending = requests.current;
    const onDeviceChange = () => {
      setError(undefined);
      void refresh();
    };
    void refresh();
    media?.addEventListener("devicechange", onDeviceChange);
    return () => {
      ++pending.inventory;
      ++pending.discovery;
      setDetecting(false);
      media?.removeEventListener("devicechange", onDeviceChange);
    };
  }, [enabled, refresh]);

  const sharedUsb = managed.state !== null || managed.denied;
  // The provider is physically local only when the UI is accessed on loopback.
  // Model IDs alone cannot identify a device belonging to a remote browser.
  const localBrowser = typeof window !== "undefined" && ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
  const localMatches = cameras.filter(camera => managedUsbLabel.test(camera.label));
  const sharedMatch = localBrowser && (managed.state?.available === true || managed.denied)
    && localMatches.length === 1 ? localMatches[0] : undefined;
  const browserCameras = cameras.filter(camera => camera !== sharedMatch);

  async function detect(browserAccess = false) {
    const request = ++requests.current.discovery;
    setDetecting(true);
    setError(undefined);
    try {
      // A generic permission request may open the server-owned camera.
      // For a managed installation, inventory detection stays passive.
      if (sharedUsb && !browserAccess) {
        await Promise.all([managed.refresh(true), refresh()]);
        return;
      }
      const media = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
      try {
        if (request !== requests.current.discovery) return;
        const found = await refresh();
        if (request === requests.current.discovery && found?.length === 0) setError("missing");
      } finally {
        media.getTracks().forEach(track => track.stop());
      }
    } catch (problem) {
      if (request === requests.current.discovery) setError(cameraError(problem));
    } finally {
      if (request === requests.current.discovery) setDetecting(false);
    }
  }

  const inventory = knownNames.filter(name => !sharedMatch || name !== sharedMatch.label).flatMap<{ name: string; deviceId?: string; virtual: boolean }>(name => {
    const matches = browserCameras.filter(camera => camera.label === name);
    const virtual = virtualCamera.test(name);
    if (!matches.length) return [{ name, virtual }];
    return matches.map((camera, index) => ({
      name: matches.length > 1 ? name + " (" + (index + 1) + ")" : name,
      deviceId: camera.deviceId,
      virtual,
    }));
  });
  return { cameras: browserCameras.filter(camera => !virtualCamera.test(camera.label)), inventory, detect: () => detect(), grantBrowserAccess: () => detect(true), unlabeled, detecting, error, refresh, managed };
}

export function UsbCameras({ language, pc }: { language: Language; pc: ReturnType<typeof usePcCameras> }) {
  const t = copy[language];
  const { cameras, detect, detecting, error, refresh } = pc;
  return (
    <div className="grid min-w-0 gap-2 sm:gap-4">
      {pc.managed.state && <ManagedUsbCamera language={language} state={pc.managed.state} refresh={pc.managed.refresh} />}
      {cameras.map(camera => {
        const sameName = cameras.filter(input => input.label === camera.label);
        const name = sameName.length > 1 ? camera.label + " (" + (sameName.indexOf(camera) + 1) + ")" : camera.label;
        return <UsbCamera key={camera.deviceId} deviceId={camera.deviceId} name={name}
          language={language} refresh={refresh} />;
      })}
      {pc.unlabeled && (pc.managed.state !== null || pc.managed.denied) && error !== "unavailable" && <Button type="button" size="sm" variant="outline"
        disabled={detecting} onClick={() => void pc.grantBrowserAccess()}>{t.browserAccess}</Button>}
      {!cameras.length && !pc.managed.state && !pc.managed.denied && error !== "unavailable" && (
        <div className="px-1">
          <Button type="button" size="sm" variant="outline" aria-label={t.title + " · " + t.detect}
            disabled={detecting} onClick={() => void detect()}>{detecting ? t.detecting : t.detect}</Button>
        </div>
      )}
      {!cameras.length && error && <p className="px-1 text-sm text-theme-secondary" role="status">{t[error]}</p>}
    </div>
  );
}

function ManagedUsbCamera({ language, state, refresh }: {
  language: Language;
  state: ManagedUsbState;
  refresh: () => Promise<ManagedUsbState | null | undefined>;
}) {
  const t = copy[language];
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(false);
  async function toggle(enabled: boolean) {
    setPending(true);
    setError(false);
    try {
      const response = await fetch(managedUsbApi + "/preview", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled }), signal: AbortSignal.timeout(20000),
      });
      if (!response.ok) throw new Error("USB preview control failed");
      await refresh();
    } catch { setError(true); }
    finally { setPending(false); }
  }

  return <CameraTile name={t.managedTitle} subtitle={managedUsbStatus(state, language)} actions={<>
    <VisionCameraLink language={language} />
    {!state.legacy && <Switch checked={state.enabled === true} disabled={pending || state.reason === "stopping" || (!state.enabled && state.available !== true)}
      aria-label={t.managedTitle + " · " + t.power} onCheckedChange={enabled => void toggle(enabled)} />}
  </>}>
    <ProviderPreview streaming={state.enabled === true && state.streaming} url={managedUsbApi + "/preview.mjpg"}
      label={t.managedTitle + " · " + t.preview} language={language}
      overlay={(getFrame, zoom) => <VisionOverlay active source="rgbd" getFrame={getFrame} style={{ transform: `scale(${zoom})` }} />} />
    {state.enabled && !state.streaming && <p className="text-sm text-theme-secondary" role="status">{t.noImage}</p>}
    {error && <p className="text-sm text-theme-secondary" role="status">{t.failed}</p>}
  </CameraTile>;
}

export function UsbCamera({ deviceId, name, language, refresh, inventoryLabel }: {
  deviceId: string;
  name: string;
  language: Language;
  inventoryLabel?: string;
  refresh: () => Promise<MediaDeviceInfo[] | undefined>;
}) {
  const t = copy[language];
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const generation = useRef(0);
  const openingTimer = useRef<number | undefined>(undefined);
  const [phase, setPhase] = useState<"idle" | "opening" | "live">("idle");
  const [error, setError] = useState<CameraError>();
  const [zoom, setZoom] = useState(1);

  const release = useCallback(() => {
    ++generation.current;
    window.clearTimeout(openingTimer.current);
    stream.current?.getTracks().forEach(track => track.stop());
    stream.current = null;
    if (video.current) video.current.srcObject = null;
  }, []);

  const close = useCallback(() => {
    release();
    setPhase("idle");
    setZoom(1);
  }, [release]);

  useEffect(() => {
    window.addEventListener("pagehide", close);
    return () => {
      window.removeEventListener("pagehide", close);
      release();
    };
  }, [close, release]);

  async function start() {
    const request = ++generation.current;
    setError(undefined);
    setPhase("opening");
    openingTimer.current = window.setTimeout(() => {
      close();
      setError("failed");
      void refresh();
    }, 12000);
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        video: { deviceId: { exact: deviceId }, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      const preview = video.current;
      if (request !== generation.current || !preview) {
        media.getTracks().forEach(track => track.stop());
        return;
      }
      stream.current = media;
      const track = media.getVideoTracks()[0];
      if (!track || track.readyState === "ended") {
        throw new DOMException("Camera disconnected", "NotFoundError");
      }
      track.addEventListener("ended", () => {
        if (request !== generation.current) return;
        close();
        setError("missing");
        void refresh();
      }, { once: true });
      preview.srcObject = media;
      await preview.play();
      if (request === generation.current) {
        window.clearTimeout(openingTimer.current);
        setPhase("live");
      }
    } catch (problem) {
      if (request !== generation.current) return;
      close();
      setError(cameraError(problem));
      void refresh();
    }
  }

  const body = <>
      <div hidden={phase !== "live"} className="relative aspect-video overflow-hidden rounded-xl border border-theme bg-black">
        <video ref={video} aria-label={name + " · " + t.preview} muted playsInline
          className="size-full object-contain" style={{ transform: "scale(" + zoom + ")" }} />
        <VisionOverlay active={phase === "live" && !inventoryLabel} source="usb"
          deviceId={deviceId}
          getFrame={() => video.current} style={{ transform: "scale(" + zoom + ")" }} />
      </div>
      {phase === "opening" && <p className="text-xs text-theme-secondary" role="status">{t.opening}</p>}
      {phase === "live" && <CameraZoom language={language} label={t.zoom} resetLabel={t.resetZoom} zoom={zoom} setZoom={setZoom} />}
      {error && <div className="flex flex-wrap items-center gap-2">
        <p className="text-sm text-theme-secondary" role="status">{t[error]}</p>
        {!inventoryLabel && <Button type="button" size="sm" variant="outline" onClick={() => void start()}>{t.retry}</Button>}
      </div>}
  </>;

  if (inventoryLabel) return <div className="space-y-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="min-w-0">
        <h3 className="font-medium text-theme-primary [overflow-wrap:anywhere]">{name}</h3>
        <p className="text-theme-secondary">{inventoryLabel}</p>
      </div>
      <Button type="button" size="sm" variant="outline"
        aria-label={name + " · " + (phase === "idle" ? t.test : t.endTest)}
        onClick={() => phase === "idle" ? void start() : close()}>
        {phase === "idle" ? t.test : t.endTest}
      </Button>
    </div>
    {body}
  </div>;

  return (
    <CameraTile name={name} subtitle={t.title} actions={!error && (
      <Switch checked={phase !== "idle"} aria-label={name + " · " + t.preview}
        onCheckedChange={on => on ? void start() : close()} />
    )}>
      {body}
    </CameraTile>
  );
}
