"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { VisionOverlay } from "@/lib/optional-modules/vision";

import { CameraTile, CameraZoom } from "./camera-tile";

const copy = {
  pl: {
    title: "USB z PC", test: "Testuj obraz", endTest: "Zakończ test", detect: "Wykryj kamery", detecting: "Wykrywanie kamer…",
    preview: "Podgląd na żywo", opening: "Otwieranie kamery…", retry: "Sprawdź ponownie",
    zoom: "Zoom cyfrowy", resetZoom: "Resetuj zoom",
    unavailable: "Dostęp do kamer wymaga localhost lub HTTPS.",
    denied: "Przeglądarka lub Windows odmówiły dostępu do kamery.",
    missing: "Nie znaleziono dostępnej kamery na tym komputerze.",
    failed: "Nie udało się otworzyć kamery. Może być używana przez inną aplikację.",
  },
  en: {
    title: "USB from this PC", test: "Test video", endTest: "End test", detect: "Detect cameras", detecting: "Detecting cameras…",
    preview: "Live preview", opening: "Opening camera…", retry: "Check again",
    zoom: "Digital zoom", resetZoom: "Reset zoom",
    unavailable: "Camera access requires localhost or HTTPS.",
    denied: "The browser or Windows denied access to the camera.",
    missing: "No available camera was found on this computer.",
    failed: "The camera could not be opened. It may be in use by another application.",
  },
  de: {
    title: "USB an diesem PC", test: "Bild testen", endTest: "Test beenden", detect: "Kameras erkennen", detecting: "Kameras werden erkannt…",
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

export function usePcCameras(enabled: boolean) {
  const [cameras, setCameras] = useState<MediaDeviceInfo[]>([]);
  const [knownNames, setKnownNames] = useState<string[]>([]);
  const [detecting, setDetecting] = useState(false);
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
        setKnownNames(rememberCameraNames(cameras.map(camera => camera.label)));
      }
      return cameras;
    } catch (problem) {
      if (request === requests.current.inventory) {
        setCameras([]);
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

  async function detect() {
    const request = ++requests.current.discovery;
    setDetecting(true);
    setError(undefined);
    try {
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

  const inventory = knownNames.flatMap<{ name: string; deviceId?: string; virtual: boolean }>(name => {
    const matches = cameras.filter(camera => camera.label === name);
    const virtual = virtualCamera.test(name);
    if (!matches.length) return [{ name, virtual }];
    return matches.map((camera, index) => ({
      name: matches.length > 1 ? name + " (" + (index + 1) + ")" : name,
      deviceId: camera.deviceId,
      virtual,
    }));
  });
  return { cameras: cameras.filter(camera => !virtualCamera.test(camera.label)), inventory, detect, detecting, error, refresh };
}

export function UsbCameras({ language, pc }: { language: Language; pc: ReturnType<typeof usePcCameras> }) {
  const t = copy[language];
  const { cameras, detect, detecting, error, refresh } = pc;
  return (
    <div className="grid min-w-0 gap-2 sm:gap-4">
      {cameras.map(camera => {
        const sameName = cameras.filter(input => input.label === camera.label);
        const name = sameName.length > 1 ? camera.label + " (" + (sameName.indexOf(camera) + 1) + ")" : camera.label;
        return <UsbCamera key={camera.deviceId} deviceId={camera.deviceId} name={name}
          language={language} refresh={refresh} />;
      })}
      {!cameras.length && error !== "unavailable" && (
        <div className="px-1">
          <Button type="button" size="sm" variant="outline" aria-label={t.title + " · " + t.detect}
            disabled={detecting} onClick={() => void detect()}>{detecting ? t.detecting : t.detect}</Button>
        </div>
      )}
      {!cameras.length && error && <p className="px-1 text-sm text-theme-secondary" role="status">{t[error]}</p>}
    </div>
  );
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
