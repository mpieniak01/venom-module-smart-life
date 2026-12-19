"use client";

import { ChevronRight, History as HistoryIcon } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";

import { supportsVacuumMap, VacuumMap } from "./vacuum-map";
import { CameraControls } from "./camera-controls";
import { CameraDetails, type PreviewControl } from "./camera-details";
import { api, brightnessPercent, displayMode, type DetailsCopy, type Device, type Metric } from "./devices";

type Reading = { entity_id: string; name: string; state: string; unit: string | null };
type DeviceInfoResponse = {
  vacuum_map?: {
    active: string | null;
    rooms: string[] | null;
    backups: number | null;
    map_reference: boolean;
    route_reference: boolean;
  } | null;
  state: string;
  last_changed: string | null;
  last_updated: string | null;
  color_mode: string | null;
  effect: string | null;
  readings: Reading[];
};

type DeviceInfoProps = {
  previewControl?: PreviewControl;
  initialExpanded?: boolean;
  device: Device;
  devices: Device[];
  copy: DetailsCopy;
  language: string;
  states: Record<string, string>;
  onHistory: () => void;
  mobile: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  icon: ReactNode;
  children?: ReactNode;
};

function InfoReadings({ device, devices, copy, language, states }: Omit<DeviceInfoProps, "onHistory" | "mobile" | "icon" | "open" | "onOpenChange">) {
  const [info, setInfo] = useState<DeviceInfoResponse | "error">();
  const [attempt, setAttempt] = useState(0);
  const label = copy.moreInfo;

  useEffect(() => {
    const controller = new AbortController();
    let fetching = false;

    async function read() {
      if (fetching) return;
      fetching = true;
      try {
        const response = await fetch(api + "/devices/" + encodeURIComponent(device.entity_id) + "/details", {
          signal: controller.signal, cache: "no-store",
        });
        if (!response.ok) throw new Error("Device details could not be loaded");
        const result: DeviceInfoResponse = await response.json();
        if (!controller.signal.aborted) setInfo(result);
      } catch {
        if (!controller.signal.aborted) setInfo("error");
      } finally {
        fetching = false;
      }
    }

    void read();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void read();
    }, 10000);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [device.entity_id, attempt]);

  const formatDate = new Intl.DateTimeFormat(language, { dateStyle: "medium", timeStyle: "short" });
  const formatNumber = new Intl.NumberFormat(language);
  function time(value: string) {
    const date = Date.parse(value);
    return Number.isNaN(date) ? value : formatDate.format(date);
  }
  const stateLabel = (state: string) => states[state] ?? label.values[state as keyof typeof label.values] ?? state;
  function readingValue(state: string, unit: string | null) {
    if (state === "unavailable" || state === "unknown") return states[state] ?? copy.unavailable;
    const value = /^-?\d+(\.\d+)?$/.test(state) ? formatNumber.format(Number(state)) : stateLabel(state);
    return unit ? value + " " + unit : value;
  }

  const rows: { name: string; value: string }[] = [];
  const light = device.light;
  if (light?.brightness_supported) {
    const levels = Object.entries(light.member_brightness);
    if (levels.length) {
      rows.push(...levels.map(([id, value]) => ({
        name: devices.find(entry => entry.entity_id === id)?.name ?? id,
        value: value === null ? "—" : brightnessPercent(value) + "%",
      })));
    } else {
      rows.push({ name: copy.brightness, value: light.brightness_pct === null ? "—" : light.brightness_pct + "%" });
    }
  }
  if (light?.min_kelvin != null && light.max_kelvin != null) {
    rows.push({ name: copy.temperature, value: light.kelvin === null ? "—" : light.kelvin + " K" });
    rows.push({ name: label.temperatureRange, value: light.min_kelvin + "–" + light.max_kelvin + " K" });
  }
  if (light?.rgb) {
    const color = light.rgb.map(channel => channel.toString(16).padStart(2, "0")).join("");
    rows.push({ name: copy.color, value: "#" + color });
  }
  if (device.purifier) {
    const { mode, measurements } = device.purifier;
    rows.push({ name: copy.mode, value: mode ? displayMode(mode, copy) : "—" });
    for (const [metric, reading] of Object.entries(measurements)) {
      rows.push({ name: copy.metrics[metric as Metric], value: readingValue(reading.state, reading.unit) });
    }
  }
  if (info && info !== "error") {
    rows.unshift({ name: copy.state, value: stateLabel(info.state) });
    if (info.color_mode) {
      const mode = info.color_mode === "color_temp" ? copy.temperature : info.color_mode.toUpperCase();
      rows.push({ name: label.colorMode, value: mode });
    }
    if (info.effect) rows.push({ name: label.effect, value: stateLabel(info.effect) });
    for (const item of info.readings) {
      rows.push({
        name: item.name,
        value: item.entity_id.startsWith("event.") ? states[item.state] ?? time(item.state) : readingValue(item.state, item.unit),
      });
    }
    const map = info.vacuum_map;
    if (map) {
      const text = copy.vacuumMap;
      rows.push(
        { name: text.active, value: map.active ?? text.missing },
        { name: text.rooms, value: map.rooms?.length ? map.rooms.length + " · " + map.rooms.join(", ") : map.rooms ? "0" : text.missing },
        { name: text.backups, value: map.backups == null ? text.missing : formatNumber.format(map.backups) },
        { name: text.plan, value: map.map_reference ? text.available : text.missing },
        { name: text.route, value: map.route_reference ? text.available : text.missing },
      );
    }
    if (info.last_changed) rows.push({ name: label.lastChanged, value: time(info.last_changed) });
    if (info.last_updated) rows.push({ name: label.lastUpdated, value: time(info.last_updated) });
  }

  return (
    <div className="space-y-3">
      {rows.length > 0 && (
        <dl className="rounded-xl border border-theme bg-theme-overlay px-3">
          {rows.map(({ name, value }, index) => (
            <div key={name + index} className="flex items-start justify-between gap-3 py-2 text-sm"
              style={index === 0 ? undefined : { borderTop: "1px solid var(--ui-border)" }}>
              <dt className="min-w-0 text-theme-secondary">{name}</dt>
              <dd className="min-w-0 max-w-[55%] break-words text-right font-medium tabular-nums text-theme-primary">{value}</dd>
            </div>
          ))}
        </dl>
      )}
      {!info && <p role="status" className="text-sm text-theme-secondary">{label.loading}</p>}
      {info === "error" && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-2 text-sm text-theme-secondary">
          <p>{label.error}</p>
          <Button type="button" size="sm" variant="outline" onClick={() => {
            setInfo(undefined);
            setAttempt(value => value + 1);
          }}>{copy.retry}</Button>
        </div>
      )}
    </div>
  );
}

export function DeviceInfo({
  device, devices, copy, language, states, onHistory, mobile, icon, open, onOpenChange, previewControl, initialExpanded, children,
}: DeviceInfoProps) {
  const historyRequested = useRef(false);
  const vacuumMap = supportsVacuumMap(device.entity_id);
  const [manualExpansion, setCameraExpanded] = useState<boolean>();
  const cameraExpanded = manualExpansion ?? Boolean(initialExpanded);

  return (
    <Dialog open={open} onOpenChange={value => {
      if (!value) setCameraExpanded(undefined);
      onOpenChange(value);
    }}>
      {mobile ? (
        <DialogTrigger asChild>
          <Button type="button" variant="ghost" icon className="size-11 rounded-lg p-0"
            aria-label={device.name + " · " + copy.moreInfo.title} title={copy.moreInfo.title}>
            <ChevronRight aria-hidden className="size-4" />
          </Button>
        </DialogTrigger>
      ) : (
        <h2 className="min-w-0 flex-1 font-semibold text-theme-primary">
          <DialogTrigger asChild>
            <button type="button" title={copy.moreInfo.title}
              className="inline-flex max-w-full items-center gap-1 rounded text-left hover:text-violet-300 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400">
              {icon}
              <span data-smart-home-device-label>{device.name}</span>
              <ChevronRight aria-hidden className="h-4 w-4 shrink-0 text-theme-muted" />
            </button>
          </DialogTrigger>
        </h2>
      )}
      <DialogContent style={{
        ...(vacuumMap ? {padding: "clamp(12px, 3vw, 24px)", gap: "10px", gridTemplateColumns: "minmax(0, 1fr)"} : {}),
        width: "calc(100% - 2rem)", maxWidth: cameraExpanded ? "58rem" : vacuumMap ? "49rem" : undefined, maxHeight: "min(85dvh, 46rem)", overflowY: "auto",
        backgroundColor: "var(--bg-base, #031627)", borderColor: "var(--ui-border)",
        boxShadow: "0 24px 56px rgb(0 0 0 / 35%)",
      }}
        onEscapeKeyDown={event => {
          if (!cameraExpanded) return;
          event.preventDefault();
          setCameraExpanded(false);
        }}
        onCloseAutoFocus={event => {
          if (!historyRequested.current) return;
          historyRequested.current = false;
          event.preventDefault();
          onHistory();
        }}>
        <DialogHeader className="pr-6">
          <DialogTitle>{device.name}</DialogTitle>
          <DialogDescription className="sr-only">{copy.moreInfo.title}</DialogDescription>
        </DialogHeader>
        {open && !cameraExpanded && children}
        {open && device.device_type === "camera" && <CameraDetails key={device.entity_id} entityId={device.entity_id}
          language={language} canLive={device.camera_live} cameraOn={device.state === "on"} control={previewControl}
          expanded={cameraExpanded} setExpanded={setCameraExpanded} />}
        {open && device.camera_controls && <CameraControls key={"controls:" + device.entity_id}
          entityId={device.entity_id} language={language} />}
        {open && vacuumMap && <VacuumMap key={device.entity_id} entity={device.entity_id} language={language} />}
        {open && !cameraExpanded && <InfoReadings device={device} devices={devices} copy={copy} language={language} states={states} />}
        {!cameraExpanded && <div>
          <Button type="button" variant="outline" size="sm" onClick={() => {
            historyRequested.current = true;
            setCameraExpanded(undefined);
            onOpenChange(false);
          }}>
            <HistoryIcon aria-hidden className="h-4 w-4" />{copy.history}
          </Button>
        </div>}
      </DialogContent>
    </Dialog>
  );
}
