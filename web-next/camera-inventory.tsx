"use client";

import Link from "next/link";
import { useCallback, useState } from "react";

import { Button } from "@/components/ui/button";

import { CameraDetails } from "./camera-details";
import { api, type Device } from "./devices";
import { LoonaReservationControls } from "./loona-reservation";
import { UsbCamera, type usePcCameras } from "./usb-camera";

const copy = {
  pl: {
    title: "Inwentarz i testy kamer", home: "Home Assistant", pc: "Ten komputer",
    virtual: "Źródło wirtualne", detected: "Wykryta przez przeglądarkę", missing: "Niewykryta teraz",
    robot: "Podgląd w osobnym module", emptyPc: "Przeglądarka nie udostępniła nazw kamer.",
    unavailable: "Stan niedostępny", test: "Testuj obraz", end: "Zakończ test", failed: "Brak obrazu.",
    check: "Sprawdź dostępność", checking: "Sprawdzanie…", checkFailed: "Nie udało się odczytać stanu.",
    cameraOff: "Kamera wyłączona lub niedostępna.", noLive: "Dla tej kamery nie skonfigurowano podglądu.",
    cameraFound: "Kamera wykryta. Możesz przetestować obraz.", detect: "Wykryj kamery PC",
    riderOnline: "Rider-Pi odpowiada. Obraz sprawdzisz w panelu robota.", riderOffline: "Rider-Pi jest offline.",
  },
  en: {
    title: "Camera inventory and tests", home: "Home Assistant", pc: "This computer",
    virtual: "Virtual source", detected: "Detected by the browser", missing: "Not currently detected",
    robot: "Preview in a separate module", emptyPc: "The browser did not provide camera names.",
    unavailable: "Status unavailable", test: "Test video", end: "End test", failed: "No video received.",
    check: "Check availability", checking: "Checking…", checkFailed: "Could not read the status.",
    cameraOff: "The camera is off or unavailable.", noLive: "Live preview is not configured for this camera.",
    cameraFound: "Camera detected. You can now test video.", detect: "Detect PC cameras",
    riderOnline: "Rider-Pi responds. Check the picture in the robot panel.", riderOffline: "Rider-Pi is offline.",
  },
  de: {
    title: "Kamerainventar und Tests", home: "Home Assistant", pc: "Dieser Computer",
    virtual: "Virtuelle Quelle", detected: "Vom Browser erkannt", missing: "Derzeit nicht erkannt",
    robot: "Vorschau in einem separaten Modul", emptyPc: "Der Browser hat keine Kameranamen geliefert.",
    unavailable: "Status nicht verfügbar", test: "Bild testen", end: "Test beenden", failed: "Kein Bild empfangen.",
    check: "Verfügbarkeit prüfen", checking: "Wird geprüft…", checkFailed: "Der Status konnte nicht gelesen werden.",
    cameraOff: "Die Kamera ist aus oder nicht verfügbar.", noLive: "Für diese Kamera ist keine Vorschau eingerichtet.",
    cameraFound: "Kamera erkannt. Das Bild kann jetzt getestet werden.", detect: "PC-Kameras erkennen",
    riderOnline: "Rider-Pi antwortet. Prüfe das Bild im Roboter-Panel.", riderOffline: "Rider-Pi ist offline.",
  },
} as const;

type Language = keyof typeof copy;

export function isCameraDevice(device: Device) {
  return device.device_type === "camera" || device.entity_id.startsWith("camera.");
}

export function cameraInventoryTitle(language: Language) {
  return copy[language].title;
}

async function readStatus<T>(url: string): Promise<T> {
  const response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(6000) });
  if (!response.ok) throw new Error("Status unavailable");
  return response.json();
}

function CheckAvailability({ name, language, check }: {
  name: string; language: Language; check: () => Promise<string>;
}) {
  const t = copy[language];
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState("");

  async function run() {
    setPending(true);
    setResult("");
    try {
      setResult(await check());
    } catch {
      setResult(t.checkFailed);
    } finally {
      setPending(false);
    }
  }

  return <div className="flex flex-wrap items-center justify-end gap-2">
    {result && <p className="text-theme-secondary" role="status">{result}</p>}
    <Button type="button" size="sm" variant="outline" aria-label={name + " · " + t.check}
      disabled={pending} onClick={() => void run()}>{pending ? t.checking : t.check}</Button>
  </div>;
}

function HomeCameraTest({ language, device, state }: { language: Language; device: Device; state: string }) {
  const t = copy[language];
  const [testing, setTesting] = useState(false);
  const [failure, setFailure] = useState(false);
  const failPreview = useCallback(() => {
    setTesting(false);
    setFailure(true);
  }, []);
  const canTest = device.camera_live && device.state === "on";
  return <div className="space-y-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h3 className="font-medium text-theme-primary">{device.name}</h3>
        <p className="text-theme-secondary">{t.home} · {state}</p>
      </div>
      {canTest ? (
        <Button type="button" size="sm" variant="outline" aria-label={device.name + " · " + (testing ? t.end : t.test)}
          onClick={() => { setTesting(!testing); setFailure(false); }}>{testing ? t.end : t.test}</Button>
      ) : <CheckAvailability name={device.name} language={language} check={async () => {
        const current = await readStatus<Device[]>(api + "/devices");
        const camera = current.find(item => item.entity_id === device.entity_id);
        if (!camera || camera.state !== "on") return t.cameraOff;
        return camera.camera_live ? t.cameraFound : t.noLive;
      }} />}
    </div>
    {canTest && testing && <CameraDetails entityId={device.entity_id} language={language} canLive cameraOn inline testOnly
      expanded={false} setExpanded={() => {}} onInlineError={failPreview} />}
    {failure && <p className="text-theme-secondary" role="status">{t.failed}</p>}
  </div>;
}

export function CameraInventory({ language, devices, pc, states, offline }: {
  language: Language;
  devices: Device[];
  pc: ReturnType<typeof usePcCameras>;
  states: Record<string, string>;
  offline: boolean;
}) {
  const t = copy[language];
  const row = "flex flex-wrap items-center justify-between gap-2";
  const homeCameras = devices.filter(isCameraDevice);
  return (
    <section id="smart-life-camera-inventory" aria-labelledby="smart-life-camera-inventory-title"
      className="glass-panel scroll-mt-6 space-y-3 rounded-2xl p-3 sm:p-5">
      <header className={row}>
        <h2 id="smart-life-camera-inventory-title" className="font-semibold text-theme-primary">{t.title}</h2>
        {pc.error !== "unavailable" && <Button type="button" size="sm" variant="outline" disabled={pc.detecting}
          onClick={() => void pc.detect()}>{pc.detecting ? t.checking : t.detect}</Button>}
      </header>
      <ul className="divide-y divide-[var(--ui-border)] text-sm">
        {homeCameras.map(device => (
          <li key={device.entity_id} className="py-2">
            <HomeCameraTest key={String(device.state === "on" && device.camera_live)} language={language}
              device={device} state={offline ? t.unavailable : states[device.state] ?? device.state} />
          </li>
        ))}
        {pc.inventory.map(camera => {
          const source = camera.virtual ? t.virtual : t.pc;
          return <li key={camera.deviceId ?? "missing:" + camera.name} className="py-2">
            {camera.deviceId ? <UsbCamera deviceId={camera.deviceId} name={camera.name} language={language}
              refresh={pc.refresh} inventoryLabel={source + " · " + t.detected} />
            : <div className={row}>
              <div>
                <h3 className="font-medium text-theme-primary [overflow-wrap:anywhere]">{camera.name}</h3>
                <p className="text-theme-secondary">{source} · {t.missing}</p>
              </div>
              <CheckAvailability name={camera.name} language={language} check={async () => {
                const cameras = await pc.refresh();
                if (!cameras) return t.checkFailed;
                return cameras.some(input => input.label === camera.name) ? t.cameraFound : t.missing;
              }} />
            </div>}
          </li>;
        })}
        {!pc.inventory.length && <li className={row + " py-2"}>
          <span className="font-medium text-theme-primary">{t.pc}</span>
          <span className="text-theme-secondary">{t.emptyPc}</span>
        </li>}
        <li className={row + " py-2"}>
          <div>
            <h3><Link href="/rider" prefetch={false} className="font-medium text-theme-primary underline underline-offset-4">Rider-Pi</Link></h3>
            <p className="text-theme-secondary">{t.robot}</p>
          </div>
          <CheckAvailability name="Rider-Pi" language={language} check={async () => {
            const status = await readStatus<{ connection?: { status?: string } }>("/api/v1/rider/status");
            if (status.connection?.status === "offline") return t.riderOffline;
            return status.connection?.status === "online" ? t.riderOnline : t.unavailable;
          }} />
        </li>
        <li className="py-2"><LoonaReservationControls language={language} /></li>
      </ul>
    </section>
  );
}
