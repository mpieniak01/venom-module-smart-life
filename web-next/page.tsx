"use client";

import { CheckCircle2, ChevronDown, Fan, Lightbulb, Plug, RefreshCw, Tv, WifiOff } from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useRef, useState, useSyncExternalStore, type CSSProperties } from "react";

import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { useLanguage } from "@/lib/i18n";

import { activityCopy, type ActivityPeriod, type ActivitySourceFilter } from "./activity-data";
import { Automations, automationCopy } from "./automations";
import { readConnectionIssue, type ConnectionIssue } from "./connection";

import { SmartHomeCameraTile } from "./camera-details";
import { parseWifiCameraStates, currentCameraSource, useCameraFeed } from "./camera-source";
import { CameraInventory, cameraInventoryTitle, isCameraDevice } from "./camera-inventory";
import { QuestCamera, useQuestCamera } from "./quest-camera";
import { RobotCameras, useRobotCameras } from "./robot-cameras";
import { UsbCameras, usePcCameras } from "./usb-camera";
import { LightDetails, PurifierDetails, VacuumActions, VacuumMode } from "./device-details";
import { HomeMapButton, supportsVacuumMap } from "./vacuum-map";
import { DeviceInfo } from "./device-info";
import { api, detailsCopy, type Device, type DeviceCommand, type PowerResult } from "./devices";
import type { Period } from "./history";

import { Scenes } from "./scenes";
import { TelevisionDetails } from "./television";
import { weatherCopy, type WeatherPeriod } from "./weather-data";

import { PanelPlaceholder } from "./panel-placeholder";

const ActivityView = lazy(() => import("./activity-view").then(module => ({ default: module.ActivityView })));
const WeatherView = lazy(() => import("./weather-view").then(module => ({ default: module.WeatherView })));
const SmartTV = lazy(() => import("./smart-tv/index").then(module => ({ default: module.SmartTV })));
const History = lazy(() => import("./history").then(module => ({ default: module.History })));

const homeTabs = ["devices", "history", "scenes", "automations"] as const;
const areas = ["home", "activity", "weather", "smart-tv"] as const;
type HomeTab = (typeof homeTabs)[number];
type Area = (typeof areas)[number];
type PersonalArea = Exclude<Area, "home">;
const personalAreas = ["activity", "weather", "smart-tv"] as const;

const mobilePilotQuery = "(max-width: 800px)";

function subscribeToMobileViewport(onChange: () => void) {
  const query = window.matchMedia?.(mobilePilotQuery);
  query?.addEventListener("change", onChange);
  return () => query?.removeEventListener("change", onChange);
}

function isMobileViewport() {
  return window.matchMedia?.(mobilePilotQuery).matches ?? false;
}

function serverViewport() { return false; }

const messages = {
  pl: {
    homeHistory: "Historia domu", controls: "Sterowanie", refresh: "Odśwież", loading: "Sprawdzam połączenie z Home Assistantem…",
    pending: "Oczekiwanie na potwierdzenie zmiany stanu.",
    online: "Home Assistant · online",
    issues: {
      offline: "Home Assistant nie odpowiada. Jeśli są zatrzymane, uruchom Docker Desktop i kontener home-assistant. Potem odśwież.",
      auth: "Home Assistant odrzucił token Venoma. Sprawdź token dostępu.",
      homeAssistantError: "Home Assistant odpowiada błędem. Sprawdź jego panel i odśwież.",
      operatorAccess: "Otwórz Smart Home z dozwolonego adresu Venoma w zaufanej sieci lokalnej.",
      config: "Połączenie z Home Assistantem wymaga konfiguracji w Venomie.",
      venom: "Panel nie może odczytać danych z Venoma. Sprawdź, czy Venom działa, i odśwież.",
    },
    action: "Nie udało się potwierdzić polecenia. Odśwież stan urządzenia.",
    states: { on: "Włączone", off: "Wyłączone", unavailable: "Niedostępne", unknown: "Nieznany",
      docked: "W bazie", cleaning: "Sprząta", idle: "W gotowości", paused: "Wstrzymane",
      returning: "Wraca do bazy", error: "Błąd" },
  },
  en: {
    homeHistory: "Home history", controls: "Controls", refresh: "Refresh", loading: "Checking the connection to Home Assistant…",
    pending: "Waiting for state confirmation.",
    online: "Home Assistant · online",
    issues: {
      offline: "Home Assistant is unreachable. Start Docker Desktop and the home-assistant container if they are stopped, then refresh.",
      auth: "Home Assistant rejected Venom’s token. Check the access token.",
      homeAssistantError: "Home Assistant returned an error. Check its panel and refresh.",
      operatorAccess: "Open Smart Home from an allowed Venom address on the trusted local network.",
      config: "Configure the Home Assistant connection in Venom.",
      venom: "The panel cannot read data from Venom. Check that Venom is running and refresh.",
    },
    action: "The command could not be confirmed. Refresh the device state.",
    states: { on: "On", off: "Off", unavailable: "Unavailable", unknown: "Unknown",
      docked: "Docked", cleaning: "Cleaning", idle: "Idle", paused: "Paused",
      returning: "Returning to base", error: "Error" },
  },
  de: {
    homeHistory: "Hausverlauf", controls: "Steuerung", refresh: "Aktualisieren", loading: "Verbindung zu Home Assistant wird geprüft…",
    pending: "Warte auf Bestätigung des Gerätestatus.",
    online: "Home Assistant · online",
    issues: {
      offline: "Home Assistant ist nicht erreichbar. Starte Docker Desktop und den Container home-assistant, falls sie gestoppt sind, und aktualisiere die Ansicht.",
      auth: "Home Assistant hat Venoms Token abgelehnt. Prüfe den Zugriffstoken.",
      homeAssistantError: "Home Assistant meldet einen Fehler. Prüfe dessen Oberfläche und aktualisiere die Ansicht.",
      operatorAccess: "Öffne Smart Home über eine erlaubte Venom-Adresse im vertrauenswürdigen lokalen Netz.",
      config: "Richte die Verbindung zu Home Assistant in Venom ein.",
      venom: "Die Oberfläche kann keine Daten von Venom lesen. Prüfe, ob Venom läuft, und aktualisiere die Ansicht.",
    },
    action: "Der Befehl wurde nicht bestätigt. Gerätestatus aktualisieren.",
    states: { on: "An", off: "Aus", unavailable: "Nicht verfügbar", unknown: "Unbekannt",
      docked: "In der Station", cleaning: "Reinigt", idle: "Bereit", paused: "Pausiert",
      returning: "Kehrt zur Station zurück", error: "Fehler" },
  },
};

export default function SmartHomePage() {
  const { language } = useLanguage();
  const [embedded, setEmbedded] = useState(false);
  const mobileViewport = useSyncExternalStore(subscribeToMobileViewport, isMobileViewport, serverViewport);
  const mobilePilot = embedded && mobileViewport;
  const detectPresentation = useCallback((section: HTMLElement | null) => {
    if (section) setEmbedded(Boolean(section.closest('[data-module-presentation="embedded"]')));
  }, []);
  const copy = messages[language as keyof typeof messages] ?? messages.en;
  const details = detailsCopy[language as keyof typeof detailsCopy] ?? detailsCopy.en;
  const activity = activityCopy(language);
  const weather = weatherCopy(language);
  const [homeTab, setHomeTab] = useState<HomeTab>("devices");
  const [area, setArea] = useState<Area>("home");
  const [enabledAreas, setEnabledAreas] = useState<Record<PersonalArea, boolean>>({ activity: false, weather: false, "smart-tv": false });
  const [navigationReady, setNavigationReady] = useState(false);
  const [capabilityRevision, setCapabilityRevision] = useState(0);
  const [activityPeriod, setActivityPeriod] = useState<ActivityPeriod>("7d");
  const [activitySource, setActivitySource] = useState<ActivitySourceFilter>("all");
  const [activityRevision, setActivityRevision] = useState(0);
  const [weatherPeriod, setWeatherPeriod] = useState<WeatherPeriod>("7d");
  const [weatherDay, setWeatherDay] = useState("");
  const [tvRevision, setTvRevision] = useState(0);
  const [weatherRevision, setWeatherRevision] = useState(0);
  const tab = area === "home" ? homeTab : area;
  const visibleAreas = areas.filter(item => item === "home" || enabledAreas[item]);
  const showAreaTabs = visibleAreas.length > 1;
  const areaNames = {
    home: { full: "Smart Home", short: "Smart Home" },
    activity: { full: activity.tab, short: activity.shortTab },
    "smart-tv": { full: "Smart TV", short: "TV" },
    weather: { full: weather.tab, short: weather.shortTab },
  };
  const [historyDevice, setHistoryDevice] = useState("");
  const [detailView, setDetailView] = useState<{ id: string; enlarged?: boolean }>();
  const openDetails = detailView?.id;
  const [expandedDevice, setExpandedDevice] = useState<string>();
  const [period, setPeriod] = useState<Period>("24h");
  const [historyRevision, setHistoryRevision] = useState(0);
  const tabListRef = useRef<HTMLDivElement>(null);
  const tabsRef = useRef<Partial<Record<HomeTab, HTMLButtonElement | null>>>({});
  const areaRef = useRef<Partial<Record<Area, HTMLButtonElement | null>>>({});
  const [devices, setDevices] = useState<Device[]>();
  const [refreshing, setRefreshing] = useState(false);
  const [issue, setIssue] = useState<ConnectionIssue>();
  const [pending, setPending] = useState<ReadonlySet<string>>(new Set());
  const [waitingTv, setWaitingTv] = useState<{ id: string; target: string; expires: number }[]>([]);
  const [feedback, setFeedback] = useState<"pending" | "action">();
  const refreshRequest = useRef<AbortController | null>(null);
  const submitting = useRef(new Set<string>());
  const queuedRefresh = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    const pending = new Set<PersonalArea>();
    const checked = new Set<PersonalArea>();

    async function checkCapability(item: PersonalArea) {
      if (checked.has(item) || pending.has(item) || controller.signal.aborted) return;
      pending.add(item);
      try {
        const response = await fetch(api + "/" + item + "/capabilities", {
          cache: "no-store", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(3000)]),
        });
        if (!response.ok) return;
        const capability = await response.json() as { enabled?: boolean } | null;
        const enabled = capability?.enabled;
        if (controller.signal.aborted || typeof enabled !== "boolean") return;
        checked.add(item);
        if (enabled && item === "smart-tv" && capabilityRevision === 0
            && new URLSearchParams(window.location.search).get("tab") === item) {
          setArea(item);
        }
        setEnabledAreas(previous => previous[item] === enabled ? previous : { ...previous, [item]: enabled });
        if (!enabled) setArea(previous => previous === item ? "home" : previous);
      } catch {
        // Keep the previous capability while the API is unreachable.
      } finally {
        pending.delete(item);
      }
    }

    function checkPersonalAreas() {
      if (pending.size) return;
      void Promise.all(personalAreas.map(checkCapability)).then(() => {
        if (!controller.signal.aborted) setNavigationReady(true);
      });
    }
    function retryVisible() {
      if (document.visibilityState === "visible") checkPersonalAreas();
    }

    checkPersonalAreas();
    document.addEventListener("visibilitychange", retryVisible);
    return () => {
      controller.abort();
      document.removeEventListener("visibilitychange", retryVisible);
    };
  }, [capabilityRevision]);

  useEffect(() => {
    if (area !== "home") return;
    const list = tabListRef.current;
    const button = tabsRef.current[homeTab];
    if (!button || !list) return;

    const revealTab = () => {
      const left = button.offsetLeft;
      const right = left + button.offsetWidth;
      if (left < list.scrollLeft) list.scrollLeft = left;
      else if (right > list.scrollLeft + list.clientWidth) list.scrollLeft = right - list.clientWidth;
    };

    revealTab();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(revealTab);
    observer.observe(list);
    observer.observe(button);
    return () => observer.disconnect();
  }, [area, homeTab]);

  function selectTab(next: HomeTab, focus = false) {
    setHomeTab(next);
    if (focus) tabsRef.current[next]?.focus({ preventScroll: true });
  }

  const refresh = useCallback(async function refresh(manual = false, live = false) {
    if (submitting.current.size || refreshRequest.current) {
      if (live) queuedRefresh.current = true;
      if (manual && !submitting.current.size) setRefreshing(true);
      return;
    }
    queuedRefresh.current = false;
    if (manual) setRefreshing(true);

    const controller = new AbortController();
    refreshRequest.current = controller;
    try {
      const result = await fetch(`${api}/devices`, {
        cache: "no-store", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]),
      });
      if (!result.ok) {
        const connectionIssue = await readConnectionIssue(result);
        if (!controller.signal.aborted) setIssue(connectionIssue ?? "venom");
        return;
      }
      const updated = await result.json() as Device[];
      if (controller.signal.aborted) return;
      setDevices(previous => JSON.stringify(previous) === JSON.stringify(updated) ? previous : updated);
      setIssue(undefined);
    } catch {
      if (!controller.signal.aborted) setIssue("venom");
    } finally {
      if (refreshRequest.current === controller) {
        refreshRequest.current = null;
        setRefreshing(false);
        if (queuedRefresh.current && document.visibilityState === "visible") void refresh();
      }
    }
  }, []);

  useEffect(() => {
    if (area === "smart-tv") {
      void refresh();
      return () => {
        refreshRequest.current?.abort();
        refreshRequest.current = null;
      };
    }
    if (area !== "home") return;
    let active = true;
    void refresh(false, true);
    function refreshVisible() {
      if (active && document.visibilityState === "visible") void refresh();
    }

    let stream: EventSource | undefined;
    let scheduled: number | undefined;
    let streaming = false;
    function scheduleRefresh() {
      if (!active || scheduled !== undefined) return;
      scheduled = window.setTimeout(() => {
        scheduled = undefined;
        if (active && document.visibilityState === "visible") void refresh(false, true);
      }, 150);
    }
    function syncStream() {
      if (document.visibilityState !== "visible") {
        stream?.close();
        stream = undefined;
        streaming = false;
        return;
      }
      if (typeof EventSource !== "undefined" && !stream) {
        stream = new EventSource(api + "/events");
        stream.addEventListener("ready", () => {
          streaming = true;
          scheduleRefresh();
        });
        stream.addEventListener("change", scheduleRefresh);
        stream.addEventListener("error", () => { streaming = false; });
      }
    }
    function visibilityChanged() {
      refreshVisible();
      syncStream();
    }
    syncStream();
    const timer = window.setInterval(() => {
      if (!streaming) refreshVisible();
    }, 10000);
    const reconciliation = window.setInterval(refreshVisible, 30000);
    document.addEventListener("visibilitychange", visibilityChanged);
    return () => {
      active = false;
      stream?.close();
      window.clearTimeout(scheduled);
      window.clearInterval(timer);
      window.clearInterval(reconciliation);
      document.removeEventListener("visibilitychange", visibilityChanged);
      refreshRequest.current?.abort();
      refreshRequest.current = null;
      queuedRefresh.current = false;
    };
  }, [area, refresh]);

  useEffect(() => {
    if (!waitingTv.length) return;
    const remaining = waitingTv.filter(({ id, target }) => {
      const power = devices?.find(item => item.entity_id === id)?.television?.power?.state;
      return !issue && power && power !== target;
    });
    if (remaining.length !== waitingTv.length) {
      setWaitingTv(remaining);
      return;
    }
    const poll = window.setInterval(() => void refresh(false, true), 2500);
    const nextExpiry = Math.min(...remaining.map(item => item.expires));
    const deadline = window.setTimeout(() => {
      setWaitingTv(items => items.filter(item => item.expires > nextExpiry));
      setFeedback("action");
    }, Math.max(0, nextExpiry - Date.now()));
    return () => {
      window.clearInterval(poll);
      window.clearTimeout(deadline);
    };
  }, [waitingTv, issue, devices, refresh]);

  async function submit(device: Device, command: DeviceCommand): Promise<boolean | undefined> {
    if (issue) return false;
    if (submitting.current.has(device.entity_id)) return undefined;
    const keyPress = command.endpoint === "television"
      && ["volume_up", "volume_down", "remote"].includes(command.data.action);
    if (!keyPress) {
      submitting.current.add(device.entity_id);
      setPending(new Set(submitting.current));
    }
    if (!keyPress && refreshRequest.current) {
      // A read started before the command must not overwrite its result.
      refreshRequest.current.abort();
      refreshRequest.current = null;
      setRefreshing(false);
    }
    const reportInCard = command.endpoint === "television"
      && (command.data.action === "app" || command.data.action === "youtube_link");
    const cameraPower = command.endpoint === "power" && isCameraDevice(device);
    const mute = command.endpoint === "television" && command.data.action === "mute";
    if (feedback) setFeedback(undefined);
    try {
      const result = await fetch(`${api}/devices/${encodeURIComponent(device.entity_id)}/${command.endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(command.data),
        signal: AbortSignal.timeout(command.endpoint === "television" ? 40000 : 20000),
      });
      if (!result.ok) {
        const connectionIssue = await readConnectionIssue(result);
        if (connectionIssue && !cameraPower) setIssue(connectionIssue);
        else if (!reportInCard) setFeedback("action");
        return false;
      }
      const action: PowerResult = await result.json();
      // Step and navigation responses contain the snapshot from before the command.
      if (keyPress) {
        return action.confirmed || action.accepted;
      }
      if (cameraPower && !action.confirmed) {
        setFeedback("action");
        return false;
      }
      if (cameraPower) void cameraFeed.refresh();
      setDevices(items => items?.map(item => {
        if (item.entity_id === device.entity_id) return action.device;
        if (!item.light?.member_brightness || !(device.entity_id in item.light.member_brightness)) return item;
        const level = action.device.state === "on" ? action.device.light?.brightness ?? null : null;
        return {
          ...item,
          light: { ...item.light, member_brightness: { ...item.light.member_brightness, [device.entity_id]: level } },
        };
      }));
      if (command.endpoint === "power" && device.television) {
        const id = device.entity_id;
        const request = { id, target: command.data.state, expires: Date.now() + 15000 };
        setWaitingTv(items => {
          const others = items.filter(item => item.id !== id);
          return action.confirmed ? others : [...others, request];
        });
      } else if (!mute && !action.confirmed && !action.accepted && !reportInCard) {
        setFeedback("pending");
      }
      return action.confirmed || action.accepted;
    } catch {
      if (cameraPower) setFeedback("action");
      else setIssue("venom");
      return false;
    } finally {
      if (!keyPress) {
        submitting.current.delete(device.entity_id);
        setPending(new Set(submitting.current));
        if (queuedRefresh.current && document.visibilityState === "visible") void refresh();
      }
    }
  }

  function refreshPanel() {
    setCapabilityRevision(revision => revision + 1);
    if (tab === "activity") {
      setActivityRevision(revision => revision + 1);
      return;
    }
    if (tab === "smart-tv") {
      void refresh(true);
      setTvRevision(revision => revision + 1);
      return;
    }
    if (tab === "weather") {
      setWeatherRevision(revision => revision + 1);
      return;
    }
    if (tab === "history") setHistoryRevision(revision => revision + 1);
    if (showCameraTiles) {
      void cameraFeed.refresh();
      if (showUsb) {
        void pcCameras.managed.refresh(true);
        void pcCameras.refresh();
        void quest.refresh();
        setRobotRevision(value => value + 1);
      }
    }
    void refresh(true);
  }

  const allDevices = devices ?? [];
  const devicesById = new Map(allDevices.map(device => [device.entity_id, device]));
  const groupedAmbilight = new Set(allDevices.map(device => device.television?.ambilight));
  const visibleDevices = allDevices.filter(device => !groupedAmbilight.has(device.entity_id));
  const showCameraTiles = area === "home" && tab === "devices";
  const showUsb = !embedded && showCameraTiles;
  const pcCameras = usePcCameras(showUsb);
  const quest = useQuestCamera(showUsb);
  const [robotRevision, setRobotRevision] = useState(0);
  const robotCameras = useRobotCameras(showUsb, robotRevision);
  const cameraFeed = useCameraFeed(showCameraTiles && allDevices.some(device => device.camera_live), api + "/camera-previews", api + "/camera-previews/ws", parseWifiCameraStates);
  const wifiStates = cameraFeed.state?.map(source => currentCameraSource(source, cameraFeed.fresh));
  const monitoring = visibleDevices.find(device => isCameraDevice(device) && device.camera_live)
    ?? visibleDevices.find(isCameraDevice);
  const primaryTv = visibleDevices.length > 2 ? visibleDevices.find(device => device.television) : undefined;
  const deviceRows = Math.ceil((visibleDevices.length - 1) / 2);

  return (
    <section ref={detectPresentation} aria-labelledby="smart-home-heading" className="space-y-3 sm:space-y-6 sm:p-8">
      <style>{`
        [data-smart-life-loading] {
          animation: smart-life-reveal 120ms 160ms backwards;
        }
        @keyframes smart-life-reveal { from { opacity: 0; } to { opacity: 1; } }
        @media (prefers-reduced-motion: no-preference) {
          [data-smart-life-body], [data-smart-home-device-grid] {
            animation: smart-life-reveal 140ms ease-out;
          }
        }
        [data-smart-home-range-track] {
          inset-inline: 0;
        }
        [data-smart-home-device-card][data-active] {
          background-color: color-mix(in srgb, var(--primary) 10%, var(--ui-surface));
          border-color: color-mix(in srgb, var(--primary) 35%, var(--ui-border));
        }
        [data-smart-home-device-card][data-active] [data-smart-home-device-icon] {
          color: color-mix(in srgb, var(--primary) 72%, var(--text-primary));
          background-color: color-mix(in srgb, var(--primary) 14%, var(--ui-surface));
        }
        button[data-smart-home-device-card]:enabled:hover,
        [data-smart-home-device-card]:has(> h2 > button:enabled:hover) {
          border-color: var(--ui-border-strong);
        }
        @media (max-width: 800px) {
          [data-module-presentation="embedded"] [data-smart-life-header]:not([data-active-tab="history"]):not([data-active-tab="weather"]) {
            display: none;
          }
          [data-module-presentation="embedded"] [data-smart-life-header][data-active-tab="history"],
          [data-module-presentation="embedded"] [data-smart-life-header][data-active-tab="weather"] {
            justify-content: flex-end;
          }
          [data-module-presentation="embedded"] [data-smart-life-header] h1 {
            position: absolute;
            width: 1px;
            height: 1px;
            overflow: hidden;
            clip-path: inset(50%);
            white-space: nowrap;
          }
          [data-module-presentation="embedded"] [data-smart-home-retry] {
            display: inline-flex;
          }
          [data-module-presentation="embedded"] [data-smart-home-range-hit] {
            --smart-home-range-height: 48px;
            --smart-home-range-thumb-size: 24px;
          }
          [data-module-presentation="embedded"] [data-smart-home-range-track] {
            height: 12px;
          }
          [data-module-presentation="embedded"] [data-smart-home-range-hit] input::-webkit-slider-thumb {
            width: var(--smart-home-range-thumb-size);
            height: var(--smart-home-range-thumb-size);
          }
          [data-module-presentation="embedded"] [data-smart-home-range-hit] input::-moz-range-thumb {
            width: var(--smart-home-range-thumb-size);
            height: var(--smart-home-range-thumb-size);
          }
        }
        @media (width >= 64rem) {
          [data-smart-home-device-grid] {
            align-items: start;
            gap: 1rem;
          }
          [data-smart-home-device-grid] > article {
            min-height: 0;
          }
          [data-smart-home-range-track] {
            height: 10px;
            outline: 1px solid color-mix(in srgb, var(--text-secondary) 45%, transparent);
          }
        }
        @media (width >= 80rem) {
          [data-smart-home-primary-tv] {
            grid-column: 3;
            grid-row: 1 / span var(--smart-home-device-rows);
          }
        }
        @media (width < 64rem) {
          [data-smart-home-device-heading] {
            flex-direction: row-reverse;
            flex-wrap: nowrap;
            min-height: 2.75rem;
          }
          [data-smart-home-device-actions] {
            flex: 0 0 auto;
            flex-direction: row-reverse;
          }
          [data-smart-home-device-heading] h2,
          [data-smart-home-device-heading] h2 button {
            text-align: right;
          }
          [data-smart-home-range-label] {
            flex-direction: row-reverse;
            justify-content: flex-end;
          }
          [data-smart-home-device-label] {
            order: -1;
          }
          [data-smart-home-light-controls] {
            margin-inline: -0.25rem;
            padding-inline: 0.25rem;
          }
          [data-smart-home-range-track] {
            height: 10px;
          }
        }
      `}</style>
      <header data-smart-life-header data-active-tab={tab} className="flex items-center justify-between gap-2 sm:gap-4">
        <h1 id="smart-home-heading" className="text-2xl font-semibold text-theme-primary sm:text-3xl">Smart Life</h1>
        <Button type="button" variant="outline" aria-label={copy.refresh} className="h-11" onClick={refreshPanel}
          disabled={area === "home" && (refreshing || pending.size > 0)}>
          <RefreshCw className={area === "home" && refreshing ? "size-4 animate-spin" : "size-4"} aria-hidden />
          <span className="hidden lg:block">{copy.refresh}</span>
        </Button>
      </header>
      {!navigationReady && <div aria-hidden className="h-11" />}
      {navigationReady && showAreaTabs && <div role="tablist" aria-label="Smart Life"
        className="flex min-w-0 items-center gap-1 overflow-x-auto">
        {visibleAreas.map((item, index) => (
          <Button key={item} type="button" role="tab" id={"smart-life-tab-" + item}
            aria-selected={area === item} aria-controls={"smart-life-panel-" + item}
            aria-label={areaNames[item].full}
            tabIndex={area === item ? 0 : -1} variant={area === item ? "secondary" : "ghost"}
            className="h-11 shrink-0 px-2.5 sm:px-4"
            ref={element => { areaRef.current[item] = element; }} onClick={() => setArea(item)}
            onKeyDown={event => {
              const count = visibleAreas.length;
              const next = event.key === "Home" ? 0 : event.key === "End" ? count - 1 :
                event.key === "ArrowLeft" ? (index + count - 1) % count :
                event.key === "ArrowRight" ? (index + 1) % count : undefined;
              if (next === undefined) return;
              event.preventDefault();
              const target = visibleAreas[next];
              setArea(target);
              areaRef.current[target]?.focus();
            }}>
            <span aria-hidden="true" className="sm:hidden">{areaNames[item].short}</span>
            <span aria-hidden="true" className="hidden sm:inline">{areaNames[item].full}</span>
          </Button>
        ))}
      </div>}
      {enabledAreas.activity && <section role="tabpanel" id="smart-life-panel-activity"
        aria-labelledby="smart-life-tab-activity" hidden={area !== "activity"}>
        {area === "activity" && <Suspense fallback={<PanelPlaceholder />}>
          <ActivityView language={language} period={activityPeriod}
            setPeriod={setActivityPeriod} source={activitySource} setSource={setActivitySource}
            revision={activityRevision} />
        </Suspense>}
      </section>}
      {enabledAreas.weather && <section role="tabpanel" id="smart-life-panel-weather"
        aria-labelledby="smart-life-tab-weather" hidden={area !== "weather"}>
        {area === "weather" && <Suspense fallback={<PanelPlaceholder />}>
          <WeatherView language={language} period={weatherPeriod} day={weatherDay}
            setPeriod={setWeatherPeriod} setDay={setWeatherDay} revision={weatherRevision} />
        </Suspense>}
      </section>}
      {enabledAreas["smart-tv"] && <section role="tabpanel" id="smart-life-panel-smart-tv"
        aria-labelledby="smart-life-tab-smart-tv" hidden={area !== "smart-tv"}>
        {area === "smart-tv" && <Suspense fallback={<PanelPlaceholder />}>
          <SmartTV revision={tvRevision} language={language}
            deviceId={allDevices.find(device => device.television)?.entity_id ?? ""} />
        </Suspense>}
      </section>}
      <section id="smart-life-panel-home" role={showAreaTabs ? "tabpanel" : undefined}
        aria-labelledby={showAreaTabs ? "smart-life-tab-home" : undefined}
        className="space-y-3 sm:space-y-4" hidden={area !== "home"}>
        <div className="flex min-w-0 items-center gap-2 border-b border-theme pb-1">
          <div ref={tabListRef} role="tablist" aria-label="Smart Home"
            className="relative flex min-w-0 flex-1 gap-1 overflow-x-auto p-1 sm:gap-2">
            {homeTabs.map((item, index) => (
              <Button key={item} type="button" role="tab" id={"smart-home-tab-" + item}
                aria-selected={homeTab === item} aria-controls={"smart-home-panel-" + item}
                tabIndex={homeTab === item ? 0 : -1} variant={homeTab === item ? "secondary" : "ghost"}
                className="h-11 shrink-0 px-2 sm:px-4"
                ref={element => { tabsRef.current[item] = element; }} onClick={() => selectTab(item)}
                onKeyDown={event => {
                  const next = event.key === "Home" ? 0 : event.key === "End" ? homeTabs.length - 1 :
                    event.key === "ArrowLeft" ? (index + homeTabs.length - 1) % homeTabs.length :
                    event.key === "ArrowRight" ? (index + 1) % homeTabs.length : undefined;
                  if (next === undefined) return;
                  event.preventDefault();
                  selectTab(homeTabs[next], true);
                }}>{item === "history" ? copy.homeHistory : item === "scenes" ? details.scenes.tab : item === "automations" ? automationCopy(language).tab : details.devices}
              </Button>
            ))}
          </div>
          {area === "home" && !issue && (
            <div data-smart-home-status={devices ? "online" : "loading"} role="status"
              title={devices ? copy.online : copy.loading}
              className="ml-auto flex shrink-0 items-center gap-2 whitespace-nowrap text-xs text-theme-secondary">
              {devices ? <CheckCircle2 className="size-4 text-emerald-500" aria-hidden /> :
                <RefreshCw className="size-4 motion-safe:animate-spin" aria-hidden />}
              <span className={devices ? "sr-only lg:not-sr-only" : "sr-only"}>{devices ? copy.online : copy.loading}</span>
            </div>
          )}
        </div>
        {area === "home" && issue && (
          <div data-smart-home-status="issue" role="status" className="flex items-center gap-2 text-sm text-theme-secondary">
            <WifiOff className="size-4 shrink-0" aria-hidden />
            <span>{copy.issues[issue]}</span>
            {tab !== "history" && <Button data-smart-home-retry type="button" variant="outline" className="hidden h-11"
              disabled={refreshing || pending.size > 0} onClick={refreshPanel}>{copy.refresh}</Button>}
          </div>
        )}
        {area === "home" && !issue && feedback && (
          <p role="status" data-smart-home-feedback className="text-sm text-theme-secondary">{copy[feedback]}</p>
        )}
      <section role="tabpanel" id="smart-home-panel-history" aria-labelledby="smart-home-tab-history"
        hidden={tab !== "history"}>
        {tab === "history" && <Suspense fallback={<PanelPlaceholder />}>
          <History devices={devices} deviceId={historyDevice}
            setDeviceId={setHistoryDevice} period={period} setPeriod={setPeriod} revision={historyRevision}
            copy={details} language={language} states={copy.states} offline={Boolean(issue)} />
        </Suspense>}
      </section>
      <section role="tabpanel" id="smart-home-panel-scenes" aria-labelledby="smart-home-tab-scenes"
        hidden={tab !== "scenes"}>
        {tab === "scenes" && <Scenes copy={details} offline={Boolean(issue)} refresh={() => void refresh()} />}
      </section>
      <section role="tabpanel" id="smart-home-panel-automations" aria-labelledby="smart-home-tab-automations"
        hidden={tab !== "automations"}>
        {tab === "automations" && <Automations language={language} />}
      </section>
      <section role="tabpanel" id="smart-home-panel-devices" aria-labelledby="smart-home-tab-devices"
        className="space-y-3 sm:space-y-4" hidden={tab !== "devices"}>
      {!devices && !issue ? <PanelPlaceholder /> : <>
      {showUsb && <a href="#smart-life-camera-inventory" className="inline-block text-sm text-theme-secondary underline underline-offset-4">
        {cameraInventoryTitle(language)}
      </a>}
      <div data-smart-home-device-grid className="grid gap-2 sm:grid-cols-2 sm:gap-4 xl:grid-cols-3"
        style={primaryTv ? { "--smart-home-device-rows": deviceRows } as CSSProperties : undefined}>
        {visibleDevices.map((device) => {
          const ambilight = devicesById.get(device.television?.ambilight ?? "");
          const ambilightPowerAvailable = ambilight?.state === "on" || ambilight?.state === "off";
          const camera = isCameraDevice(device);
          const vacuum = device.entity_id.startsWith("vacuum.");
          const Icon = device.television ? Tv : device.entity_id.startsWith("light.") ? Lightbulb :
            device.entity_id.startsWith("switch.") ? Plug : Fan;
          const state = copy.states[device.state as keyof typeof copy.states] ?? device.state;
          const tvPower = device.television?.power;
          const powerState = device.television ? tvPower?.state : device.state;
          const powerOn = powerState === "on";
          const powerAvailable = powerOn || powerState === "off";
          const powerSupported = !device.television || Boolean(tvPower?.can_turn_on || tvPower?.can_turn_off);
          const powerActionAvailable = !device.television || (powerOn ? tvPower?.can_turn_off : tvPower?.can_turn_on);
          const showPower = device.power_control && powerSupported;
          const busy = pending.has(device.entity_id) || Boolean(ambilight && pending.has(ambilight.entity_id));
          const controlDisabled = Boolean(issue || busy);
          const waiting = waitingTv.some(item => item.id === device.entity_id);
          const powerDisabled = waiting || controlDisabled || !powerAvailable || !powerActionAvailable;
          const powerLabel = device.name + " · " + (camera ? details.cameraStatus : details.power);
          const vacuumControls = mobilePilot ? device.vacuum_actions?.length || device.vacuum_mode?.options.length : vacuum;
          const hasExtraControls = Boolean(
            (device.light && device.power_control) || device.television || device.purifier ||
            vacuumControls
          );
          const expanded = expandedDevice === device.entity_id;
          const controlsId = "smart-home-controls-" + device.entity_id;
          const nameId = "smart-home-name-" + device.entity_id;
          const stateId = "smart-home-state-" + device.entity_id;
          const mobileStateLabel = powerAvailable ? copy.states[powerOn ? "on" : "off"] : state;
          const active = !issue && powerOn;
          const setPower = (on: boolean) => void submit(device, { endpoint: "power", data: { state: on ? "on" : "off" } });
          const cardControl = {
            "data-smart-home-device-card": "",
            "data-active": active || undefined,
            className: "flex min-h-20 w-full items-center gap-2.5 rounded-xl border border-theme bg-theme-surface px-2.5 py-2 text-start text-theme-primary sm:px-3",
          };
          const cardContent = (
            <>
              <span data-smart-home-device-icon
                className="grid size-8 shrink-0 place-items-center rounded-lg bg-theme-overlay text-theme-muted">
                <Icon className="size-5" aria-hidden />
              </span>
              <span className="min-w-0 [overflow-wrap:anywhere]">
                <span id={nameId} className="block font-semibold">{device.name}</span>
                <span id={stateId} className="mt-0.5 block text-xs font-normal text-theme-secondary">
                  {issue ? "—" : mobileStateLabel}
                </span>
              </span>
            </>
          );
          const deviceInfoProps = {
            device, devices: allDevices, copy: details, language, states: copy.states,
            open: openDetails === device.entity_id,
            initialExpanded: detailView?.id === device.entity_id && detailView.enlarged,
            onOpenChange: (open: boolean) => setDetailView(open ? { id: device.entity_id } : undefined),
            onHistory: () => {
              setHistoryDevice(device.entity_id);
              selectTab("history", true);
            },
          };
          if (camera) {
            if (!showCameraTiles) return null;
            const source = wifiStates?.find(item => item.entity_id === device.entity_id);
            const unmanagedOffline = Boolean(issue) && !source?.managed;
            const cameraState = cameraFeed.denied || unmanagedOffline ? "unknown" : source?.managed ? source.enabled === true ? "on" : source.enabled === false ? "off" : "unknown" : device.state;
            const cameraDevice = { ...device, state: cameraState };
            const cameraOn = cameraState === "on" && !cameraFeed.denied;
            const canSwitch = source?.managed ? (source.available === true && source.enabled !== null) : powerAvailable;
            const card = <SmartHomeCameraTile key={device.entity_id}
              name={device.name} status={unmanagedOffline ? details.unavailable : copy.states[cameraState as keyof typeof copy.states] ?? cameraState} entityId={device.entity_id}
              language={language} available={cameraOn && Boolean(device.camera_live)} detailsOpen={deviceInfoProps.open}
              source={unmanagedOffline || cameraFeed.denied ? undefined : source} waiting={cameraFeed.state === undefined}
              openExpanded={() => setDetailView({ id: device.entity_id, enlarged: true })}
              power={showPower && <Switch checked={cameraOn} aria-label={powerLabel}
                disabled={controlDisabled || cameraFeed.denied || !canSwitch} onCheckedChange={setPower} />}
              details={control => <DeviceInfo {...deviceInfoProps} device={cameraDevice} previewControl={control} mobile icon={null} />} />;
            return showUsb && device === monitoring ? (
              <div key={device.entity_id} className="grid min-w-0 content-start gap-2 sm:gap-4">
                {card}
                <UsbCameras language={language} pc={pcCameras} />
                <QuestCamera state={quest.state} language={language} />
                <RobotCameras controller={robotCameras} language={language} />
              </div>
            ) : card;
          }

          const deviceInfo = (
            <DeviceInfo {...deviceInfoProps} mobile={mobilePilot}
              icon={<Icon className={!issue && powerOn ? "h-5 w-5 shrink-0 text-amber-400" : "h-5 w-5 shrink-0 text-theme-muted"} aria-hidden />} />
          );
          const vacuumActions = (
            <VacuumActions device={device} disabled={controlDisabled} copy={details}
              submit={command => submit(device, command)} />
          );
          const disclosure = hasExtraControls && (
            <Button type="button" variant="ghost" icon className={mobilePilot ? "size-11 rounded-lg p-0" : "h-11 w-11 px-2 lg:hidden"}
              aria-label={device.name + " · " + copy.controls} aria-expanded={expanded}
              aria-controls={controlsId}
              onClick={() => setExpandedDevice(expanded ? undefined : device.entity_id)}>
              <ChevronDown className={expanded ? "size-4 rotate-180" : "size-4"} aria-hidden />
            </Button>
          );
          return (
            <article key={device.entity_id}
              data-smart-home-primary-tv={device === primaryTv ? true : undefined}
              className={mobilePilot ? "min-w-0" : "glass-panel flex items-start rounded-2xl p-3 sm:min-h-36 sm:p-5"}>
              <div className="min-w-0 flex-1">
                {mobilePilot ? (
                  <header className="grid grid-cols-[2.75rem_minmax(0,1fr)_2.75rem] items-center gap-1">
                    {disclosure}
                    <div className="col-start-2 min-w-0">
                      <h2 aria-labelledby={nameId}>
                        {showPower ? (
                          <button {...cardControl} type="button"
                            className={cardControl.className + " enabled:cursor-pointer disabled:cursor-not-allowed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)]"}
                            aria-label={powerLabel} aria-describedby={stateId} aria-pressed={!issue && powerOn}
                            disabled={powerDisabled} onClick={() => setPower(!powerOn)}>
                            {cardContent}
                          </button>
                        ) : (
                          <span {...cardControl}>{cardContent}</span>
                        )}
                      </h2>
                    </div>
                    {deviceInfo}
                  </header>
                ) : (
                  <header className="space-y-1">
                    <div data-smart-home-device-heading className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                      {deviceInfo}
                      <div data-smart-home-device-actions className="flex items-center gap-2">
                        {waiting && <span role="status" className="text-xs text-theme-secondary">{copy.pending}</span>}
                        {showPower && (
                          <Switch checked={!issue && powerOn} aria-label={powerLabel} disabled={powerDisabled}
                            style={!issue && powerAvailable && powerActionAvailable ? { opacity: 1 } : undefined}
                            onCheckedChange={setPower} />
                        )}
                        {vacuumActions}
                        {disclosure}
                      </div>
                    </div>
                    {!vacuum && (!showPower || !powerAvailable) && (
                      <p className="text-sm text-theme-secondary">
                        {issue ? "—" : state}
                      </p>
                    )}
                  </header>
                )}
                {hasExtraControls && (
                  <div id={controlsId} hidden={mobilePilot && !expanded}
                    className={mobilePilot ? "glass-panel mt-2 space-y-3 rounded-xl p-3 sm:p-4" :
                      `mt-2 space-y-3 sm:mt-3 ${expanded ? "" : "hidden lg:block"}`}>
                    {device.light && device.power_control && (
                      <LightDetails key={issue ?? device.state} light={device.light} name={device.name} devices={allDevices} copy={details}
                        disabled={Boolean(issue) || device.state !== "on"} busy={busy}
                        submit={command => submit(device, command)} />
                    )}
                    {device.television && (
                      <TelevisionDetails television={device.television} offline={Boolean(issue || (tvPower && !powerOn))} busy={busy || waiting}
                        copy={details}
                        submit={command => submit(device, command)} />
                    )}
                    {mobilePilot ? vacuumActions : vacuum && <p className="text-sm text-theme-secondary">{issue ? "—" : state}</p>}
                    {device.vacuum_mode && <VacuumMode device={device} disabled={controlDisabled} copy={details}
                      submit={command => submit(device, command)} />}
                    {device.purifier && (
                      <PurifierDetails purifier={device.purifier} name={device.name} copy={details} reachable={!issue}
                        showSpeed={!issue && device.state === "on" && device.power_control}
                        disabled={controlDisabled || device.state !== "on"}
                        submit={command => submit(device, command)} />
                    )}
                    {ambilight && (
                      <div className="space-y-2 border-t border-theme pt-3">
                        <div className="flex items-center gap-3">
                          {ambilight.power_control && (
                            <Switch checked={!issue && ambilight.state === "on"}
                              aria-label={ambilight.name + " · " + details.power}
                              disabled={controlDisabled || !ambilightPowerAvailable}
                              style={!issue && ambilightPowerAvailable ? { opacity: 1 } : undefined}
                              onCheckedChange={on => void submit(ambilight, {
                                endpoint: "power", data: { state: on ? "on" : "off" },
                              })} />
                          )}
                          <h3 className="text-sm font-semibold text-theme-primary">{ambilight.name}</h3>
                        </div>
                        {ambilight.state === "unavailable" && !issue && (
                          <p className="text-xs text-theme-muted">{details.unavailable}</p>
                        )}
                        {ambilight.light && ambilight.power_control && (
                          <LightDetails key={issue ?? ambilight.state} light={ambilight.light}
                            name={ambilight.name} devices={allDevices} copy={details}
                            disabled={Boolean(issue) || ambilight.state !== "on"} busy={busy}
                            submit={command => submit(ambilight, command)} />
                        )}
                      </div>
                    )}
                  </div>
                )}
                {supportsVacuumMap(device.entity_id) && (
                  <HomeMapButton entity={device.entity_id} name={device.name} language={language} />
                )}
              </div>
            </article>
          );
        })}
        {showUsb && !monitoring && <>
          <UsbCameras language={language} pc={pcCameras} />
          <QuestCamera state={quest.state} language={language} />
          <RobotCameras controller={robotCameras} language={language} />
        </>}
      </div>
      {showUsb && <CameraInventory language={language} devices={allDevices} pc={pcCameras} states={copy.states} offline={Boolean(issue)} wifiStates={wifiStates ?? []} wifiDenied={cameraFeed.denied} quest={quest.state} robots={robotCameras.states} />}
      </>}
      </section>
      </section>
    </section>
  );
}
