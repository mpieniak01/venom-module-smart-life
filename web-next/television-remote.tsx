"use client";

import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, CornerUpLeft, House } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

import { Button } from "@/components/ui/button";

import type { DetailsCopy, DeviceCommand, RemoteKey } from "./devices";

const navigation = [
  { key: "up", icon: ChevronUp, column: 2, row: 1 },
  { key: "left", icon: ChevronLeft, column: 1, row: 2 },
  { key: "ok", icon: null, column: 2, row: 2 },
  { key: "right", icon: ChevronRight, column: 3, row: 2 },
  { key: "down", icon: ChevronDown, column: 2, row: 3 },
] as const;

const keyboardKeys: Partial<Record<string, RemoteKey>> = {
  ArrowUp: "up",
  ArrowDown: "down",
  ArrowLeft: "left",
  ArrowRight: "right",
  Enter: "ok",
  Escape: "back",
};

export function TelevisionRemote({ copy, offline, busy, submit }: {
  copy: DetailsCopy["remote"];
  offline: boolean;
  busy: boolean;
  submit: (command: DeviceCommand) => Promise<boolean | undefined>;
}) {
  const hint = useId();
  const [remoteBusy, setRemoteBusy] = useState(false);
  const locked = offline || (busy && !remoteBusy);
  const running = useRef(false);
  const queued = useRef<RemoteKey[]>([]);
  useEffect(() => () => { queued.current.length = 0; }, []);

  async function press(key: RemoteKey) {
    if (offline || (busy && !running.current)) return;
    if (running.current) {
      // Keep ordered taps responsive without replaying a long burst after TV lag.
      if (queued.current.length < 3) queued.current.push(key);
      return;
    }
    running.current = true;
    setRemoteBusy(true);
    try {
      let next: RemoteKey | undefined = key;
      while (next !== undefined) {
        const accepted = await submit({ endpoint: "television", data: { action: "remote", key: next } });
        if (!accepted) return;
        next = queued.current.shift();
      }
    } finally {
      running.current = false;
      setRemoteBusy(false);
      queued.current.length = 0;
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (locked || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const key = keyboardKeys[event.key];
    if (!key) return;
    event.preventDefault();
    if (event.repeat && (key === "ok" || key === "back")) return;
    void press(key);
  }

  return (
    <section className="space-y-2 rounded-xl border border-theme bg-theme-surface p-2.5" aria-label={copy.title}>
      <div className="text-sm font-semibold text-theme-primary">{copy.title}</div>
      <div className="mx-auto grid w-fit grid-cols-3 gap-1.5 rounded-xl p-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400"
        role="group" aria-label={copy.title} aria-describedby={hint} tabIndex={locked ? -1 : 0}
        onKeyDown={onKeyDown}>
        {navigation.map(({ key, icon: Icon, column, row }) => (
          <Button key={key} type="button" aria-label={copy.key[key]} disabled={locked}
            icon variant={key === "ok" ? "primary" : "outline"} className="rounded-xl px-0"
            style={{ gridColumn: column, gridRow: row, width: "3rem", height: "3rem" }}
            onClick={() => void press(key)}>
            {Icon ? <Icon className="size-6" aria-hidden /> : "OK"}
          </Button>
        ))}
      </div>
      <div className="mx-auto grid w-fit max-w-full grid-cols-2 gap-2">
        <Button type="button" variant="outline" className="min-h-11" disabled={locked}
          onClick={() => void press("back")}>
          <CornerUpLeft aria-hidden />{copy.key.back}
        </Button>
        <Button type="button" variant="outline" className="min-h-11" disabled={locked}
          onClick={() => void press("home")}>
          <House aria-hidden />{copy.key.home}
        </Button>
      </div>
      <p className="text-center text-xs text-theme-muted [@media(pointer:coarse)]:sr-only" id={hint}>{copy.keyboard}</p>
    </section>
  );
}
