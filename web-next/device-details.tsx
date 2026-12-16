"use client";

import { Fan, House, Pause, Pipette, Play, Square, Sun, Thermometer } from "lucide-react";
import { useEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { SelectMenu } from "@/components/ui/select-menu";

import { brightnessPercent, displayMode, type DetailsCopy, type Device, type DeviceCommand, type Light, type LightSetting, type Metric } from "./devices";

type Submit = (command: DeviceCommand) => Promise<boolean | undefined>;
type LightDraft = { setting: LightSetting; sendAfter: number };
const colorPresets = ["#ffffff", "#ffae6c", "#ef4444", "#22c55e", "#3b82f6", "#a855f7"];

type TouchGesture = { id: number; x: number; y: number; startValue: number; thumbRadius: number; axis?: "x" | "y" };
const gestureThreshold = 8;
const thumbRadius = 10;

function RangeField({ icon, label, name, value, display, min, max, gradient, onChange, onCommit }: {
  icon: ReactNode; label: string; name: string; value: number; display: string;
  min: number; max: number; gradient?: boolean; onChange: (value: number) => void;
  onCommit?: (value: number | null) => void;
}) {
  const fill = max > min ? (value - min) / (max - min) * 100 : 0;
  const touch = useRef<TouchGesture | null>(null);
  const drag = useRef<{ id: number; value: number | null } | null>(null);

  function update(value: number) {
    onChange(value);
    if (drag.current) drag.current.value = value;
    else onCommit?.(value);
  }

  function startPointer(event: PointerEvent<HTMLInputElement>) {
    if (!event.isPrimary || event.button !== 0) return;
    if (onCommit) {
      event.currentTarget.setPointerCapture?.(event.pointerId);
      drag.current = { id: event.pointerId, value: null };
    }
    if (event.pointerType !== "touch") return;
    event.preventDefault();
    const thumbSize = Number.parseFloat(window.getComputedStyle(event.currentTarget).getPropertyValue("--smart-home-range-thumb-size"));
    touch.current = {
      id: event.pointerId, x: event.clientX, y: event.clientY, startValue: value,
      thumbRadius: thumbSize > 0 ? thumbSize / 2 : thumbRadius,
    };
  }

  function moveTouch(event: PointerEvent<HTMLInputElement>) {
    const gesture = touch.current;
    if (gesture?.id !== event.pointerId) return;
    if (!gesture.axis) {
      const dx = Math.abs(event.clientX - gesture.x);
      const dy = Math.abs(event.clientY - gesture.y);
      if (Math.max(dx, dy) < gestureThreshold) return;
      gesture.axis = dx > dy ? "x" : "y";
    }
    if (gesture.axis !== "x") return;

    const { width } = event.currentTarget.getBoundingClientRect();
    const distance = event.clientX - gesture.x;
    const trackWidth = Math.max(1, width - 2 * gesture.thumbRadius);
    const level = Math.min(max, Math.max(min, Math.round(gesture.startValue + distance * (max - min) / trackWidth)));
    if (level !== value) update(level);
  }

  function endPointer(event: PointerEvent<HTMLInputElement>) {
    if (touch.current?.id === event.pointerId) touch.current = null;
    if (drag.current?.id !== event.pointerId) return;
    const { value } = drag.current;
    drag.current = null;
    onCommit?.(event.type === "pointerup" ? value : null);
  }

  return (
    <div className="block">
      <span data-smart-home-range-label className="flex items-center justify-between gap-2 text-sm text-theme-secondary">
        <span className="flex items-center gap-2">{icon}{label}</span>
        <span className="whitespace-nowrap font-medium tabular-nums text-theme-primary">{display}</span>
      </span>
      <span data-smart-home-range-hit className="relative flex items-center" style={{ height: "var(--smart-home-range-height, 40px)" }}>
        <span data-smart-home-range-track aria-hidden className="pointer-events-none absolute h-2 overflow-hidden rounded-full bg-theme-overlay-strong">
          {gradient ? <span className="block h-full" style={{ background: "linear-gradient(90deg, #f59e0b, #fffbeb, #7dd3fc)" }} /> :
            <span className="block h-full rounded-full bg-violet-500" style={{ width: fill + "%" }} />}
        </span>
        <input type="range" min={min} max={max} value={value}
          aria-label={name + " · " + label} aria-valuetext={display}
          style={{ height: "var(--smart-home-range-height, 40px)", background: "transparent", border: 0, padding: 0, touchAction: "pan-y pinch-zoom" }}
          className="relative w-full cursor-pointer appearance-none rounded-md bg-transparent focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400 disabled:cursor-not-allowed
            [&::-webkit-slider-thumb]:h-5 [&::-webkit-slider-thumb]:w-5 [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-white [&::-webkit-slider-thumb]:shadow
            [&::-moz-range-thumb]:h-5 [&::-moz-range-thumb]:w-5 [&::-moz-range-thumb]:rounded-full [&::-moz-range-thumb]:border-0 [&::-moz-range-thumb]:bg-white"
          onPointerDown={startPointer} onPointerMove={moveTouch}
          onPointerUp={endPointer} onPointerCancel={endPointer} onLostPointerCapture={endPointer}
          onChange={event => {
            if (!touch.current) update(event.currentTarget.valueAsNumber);
          }} />
      </span>
    </div>
  );
}

export function LightDetails({ light, name, devices, disabled, busy, copy, submit }: {
  light: Light; name: string; devices: Device[]; disabled: boolean; busy: boolean; copy: DetailsCopy; submit: Submit;
}) {
  const [drafts, setDrafts] = useState<LightDraft[]>([]);
  const next = drafts[0];

  useEffect(() => {
    if (!next || disabled || busy) return;
    const timer = window.setTimeout(async () => {
      if (await submit({ endpoint: "light", data: next.setting }) === undefined) return;
      setDrafts(items => items.filter(item => item !== next));
    }, Math.max(0, next.sendAfter - Date.now()));
    return () => window.clearTimeout(timer);
  }, [busy, disabled, next, submit]);

  function change(setting: LightSetting) {
    const draft = { setting, sendAfter: Date.now() + 150 };
    setDrafts(items => [
      ...items.filter(item => (item.setting.kind === "brightness_raw") !== (setting.kind === "brightness_raw")),
      draft,
    ]);
  }
  const setColor = (color: string) => {
    const channel = (offset: number) => Number.parseInt(color.slice(offset, offset + 2), 16);
    change({ kind: "rgb", value: [channel(1), channel(3), channel(5)] });
  };

  const settings = drafts.map(draft => draft.setting);
  const brightness = settings.find(item => item.kind === "brightness_raw")?.value;
  const colorDraft = settings.find(item => item.kind === "rgb")?.value;
  const temperature = settings.find(item => item.kind === "temperature")?.value ?? light.kelvin;
  const effect = settings.find(item => item.kind === "effect")?.value ?? light.effect ?? "";
  const rgb = colorDraft ?? light.rgb;
  const color = rgb ? "#" + rgb.map(channel => channel.toString(16).padStart(2, "0")).join("") : null;
  const members = Object.entries(light.member_brightness ?? {});
  const levels = members.flatMap(([, level]) => level === null ? [] : [level]);
  const low = levels.length ? Math.min(...levels) : null;
  const high = levels.length ? Math.max(...levels) : null;
  const groupLevel = levels.length === members.length ? low : null;
  const level = brightness ?? (members.length ? groupLevel : light.brightness);
  const display = level == null ? "—" : brightness === undefined && high !== null && high !== level ?
    brightnessPercent(level) + "–" + brightnessPercent(high) + "%" : brightnessPercent(level) + "%";

  return (
    <fieldset data-smart-home-light-controls disabled={disabled} className="space-y-2 rounded-xl border border-theme bg-theme-overlay p-3 disabled:opacity-60">
      {light.brightness_supported && (
        <div>
          <RangeField icon={<Sun className="size-4 text-amber-400" aria-hidden />} label={copy.brightness} name={name}
            value={Math.max(1, level ?? low ?? 1)} min={1} max={255} display={display}
            onChange={value => change({ kind: "brightness_raw", value })} />
          {members.length > 0 && (
            <dl className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-theme-muted">
              {members.map(([id, value]) => (
                <div key={id} className="flex gap-1">
                  <dt>{devices.find(device => device.entity_id === id)?.name ?? id}</dt>
                  <dd className="tabular-nums">{value === null ? "—" : brightnessPercent(value) + "%"}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      )}
      {light.min_kelvin !== null && light.max_kelvin !== null && (
        <RangeField icon={<Thermometer className="size-4 text-sky-400" aria-hidden />} label={copy.temperature} name={name}
          min={light.min_kelvin} max={light.max_kelvin} value={temperature ?? light.min_kelvin}
          display={temperature === null ? "—" : temperature + " K"} gradient
          onChange={value => change({ kind: "temperature", value })} />
      )}
      {!!light.effects?.length && (
        <SelectMenu value={effect} ariaLabel={name + " · " + copy.moreInfo.effect}
          placeholder={copy.moreInfo.effect} disabled={disabled}
          options={light.effects.map(value => ({ value, label: displayMode(value, copy) }))}
          onChange={value => change({ kind: "effect", value })} />
      )}
      {light.rgb_supported && (
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2 text-sm text-theme-secondary">
            <span>{copy.color}</span><span className="font-medium tabular-nums text-theme-primary">{color ?? "—"}</span>
          </div>
          <div className="flex flex-wrap items-center gap-1" role="group" aria-label={name + " · " + copy.color}>
            {colorPresets.map(preset => (
              <button key={preset} type="button" aria-label={name + " · " + preset} aria-pressed={preset === color}
                className="grid shrink-0 place-items-center rounded-full border border-transparent focus-visible:outline focus-visible:outline-violet-400"
                style={{ width: 32, height: 32, borderColor: preset === color ? "#a78bfa" : "transparent" }}
                onClick={() => setColor(preset)}>
                <span className="block rounded-full border border-black/15" style={{ width: 20, height: 20, backgroundColor: preset }} />
              </button>
            ))}
            <label className="relative grid shrink-0 place-items-center rounded-full border border-theme bg-theme-overlay-strong text-theme-secondary focus-within:ring-2 focus-within:ring-violet-400"
              style={{ width: 32, height: 32 }}>
              <Pipette className="size-4" aria-hidden />
              <input type="color" value={color ?? "#ffffff"} aria-label={name + " · " + copy.customColor}
                className="absolute inset-0 h-full w-full cursor-pointer opacity-0" onInput={event => setColor(event.currentTarget.value)} />
            </label>
          </div>
        </div>
      )}
    </fieldset>
  );
}

type Purifier = NonNullable<Device["purifier"]>;

function PurifierSpeed({ speed, name, disabled, copy, submit }: {
  speed: NonNullable<Purifier["speed"]>; name: string; disabled: boolean;
  copy: DetailsCopy; submit: Submit;
}) {
  const [draft, setDraft] = useState<number | null>(null);
  const level = draft ?? speed.level;
  const labels = copy.purifierSpeed;

  async function commit(value: number | null) {
    if (!disabled && value !== null && value !== speed.level) {
      await submit({ endpoint: "purifier-level", data: { level: value } });
    }
    setDraft(null);
  }

  return (
    <fieldset disabled={disabled} className="space-y-1 rounded-xl border border-theme bg-theme-overlay px-3 pt-2 disabled:opacity-60">
      <RangeField icon={<Fan className="size-4 text-sky-400" aria-hidden />} label={labels.level} name={name}
        min={speed.min} max={speed.max} value={level ?? speed.min}
        display={level === null ? copy.unavailable : `${level} / ${speed.max}`}
        onChange={setDraft} onCommit={value => void commit(value)} />
      {speed.rpm != null && (
        <dl className="flex items-center justify-between gap-2 pb-2 text-sm text-theme-secondary">
          <dt>{labels.rpm}</dt>
          <dd className="font-medium tabular-nums text-theme-primary">{speed.rpm} {labels.unit}</dd>
        </dl>
      )}
    </fieldset>
  );
}

export function PurifierDetails({ purifier, name, disabled, reachable, showSpeed, copy, submit }: {
  purifier: Purifier; name: string; disabled: boolean; reachable: boolean; showSpeed: boolean;
  copy: DetailsCopy; submit: Submit;
}) {
  return (
    <div className="space-y-3">
      <dl className="grid grid-cols-2 gap-2 text-sm">
        {Object.entries(purifier.measurements).map(([metric, reading]) => (
          <div key={metric} className="rounded-lg border border-theme bg-theme-overlay p-2.5">
            <dt className="text-xs text-theme-muted">{copy.metrics[metric as Metric]}</dt>
            <dd className="font-medium tabular-nums text-theme-primary">
              {!reachable ? "—" : ["unknown", "unavailable"].includes(reading.state) ?
                copy.unavailable : [reading.state, reading.unit].filter(Boolean).join(" ")}
            </dd>
          </div>
        ))}
      </dl>
      {purifier.options.length > 0 && (
        <div className="space-y-1">
          <p className="text-sm text-theme-secondary">{copy.mode}</p>
          <SelectMenu value={reachable ? purifier.mode ?? "" : ""} ariaLabel={copy.mode} placeholder={copy.unavailable}
            disabled={disabled || purifier.mode === null}
            options={purifier.options.map(mode => ({ value: mode, label: displayMode(mode, copy) }))}
            onChange={mode => void submit({ endpoint: "purifier-mode", data: { mode } })} />
        </div>
      )}
      {showSpeed && purifier.mode?.toLowerCase() === "manual" && purifier.speed && (
        <PurifierSpeed speed={purifier.speed} name={name} disabled={disabled} copy={copy} submit={submit} />
      )}
    </div>
  );
}

const vacuumIcons = { start: Play, pause: Pause, stop: Square, return_to_base: House };

export function VacuumActions({ device, disabled, copy, submit }: {
  device: Device; disabled: boolean; copy: DetailsCopy; submit: Submit;
}) {
  if (!device.vacuum_actions?.length) return null;
  return (
    <div className="flex flex-wrap justify-end gap-1">
      {device.vacuum_actions.map(action => {
        const Icon = vacuumIcons[action];
        const label = action === "start" && device.state === "paused" ? copy.resume : copy.vacuum[action];
        return (
          <Button key={action} type="button" size="xs" icon variant="outline" disabled={disabled}
            aria-label={device.name + " · " + label} title={label}
            onClick={() => void submit({ endpoint: "vacuum", data: { action } })}>
            <Icon className="size-4" aria-hidden />
          </Button>
        );
      })}
    </div>
  );
}

export function VacuumMode({ device, disabled, copy, submit }: {
  device: Device; disabled: boolean; copy: DetailsCopy; submit: Submit;
}) {
  const mode = device.vacuum_mode;
  if (!mode?.options.length) return null;
  return (
    <div className="space-y-1">
      <p className="text-sm text-theme-secondary">{copy.cleaningMode}</p>
      <SelectMenu value={mode.mode ?? ""} ariaLabel={copy.cleaningMode} placeholder={copy.unavailable}
        disabled={disabled || mode.mode === null || !["docked", "idle", "paused"].includes(device.state)}
        options={mode.options.map(value => ({ value, label: displayMode(value, copy) }))}
        onChange={value => void submit({ endpoint: "vacuum-mode", data: { mode: value } })} />
    </div>
  );
}
