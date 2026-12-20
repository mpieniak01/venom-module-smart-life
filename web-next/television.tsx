"use client";

import { AppWindow, Music, Play, Volume1, Volume2, VolumeX } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";

import type { DetailsCopy, Device, DeviceCommand } from "./devices";
import { TelevisionRemote } from "./television-remote";

function AppIcon({ name }: { name: string }) {
  if (name === "Netflix") {
    return <span aria-hidden className="text-2xl font-black leading-none" style={{ color: "#e50914" }}>N</span>;
  }
  if (name === "YouTube") {
    return (
      <span aria-hidden className="inline-flex items-center justify-center rounded-md"
        style={{ width: "2rem", height: "1.375rem", backgroundColor: "#e60012", color: "#ffffff" }}>
        <Play size={14} fill="currentColor" />
      </span>
    );
  }
  return <AppWindow aria-hidden size={24} />;
}

export function TelevisionDetails({ television, offline, busy, copy: details, submit }: {
  television: NonNullable<Device["television"]>;
  offline: boolean;
  busy: boolean;
  copy: Pick<DetailsCopy, "television" | "remote">;
  submit: (command: DeviceCommand) => Promise<boolean | undefined>;
}) {
  const copy = details.television;
  const [pressing, setPressing] = useState(false);
  const disabled = offline || busy || pressing;
  const muted = television.muted;
  const [selectedApp, setSelectedApp] = useState("");
  const [launchStatus, setLaunchStatus] = useState<"launching" | "launchFailed">();
  const app = television.apps.includes(selectedApp) ? selectedApp : "";
  const launching = launchStatus === "launching";

  async function press(command: DeviceCommand) {
    setPressing(true);
    try {
      return await submit(command);
    } finally {
      setPressing(false);
    }
  }

  function changeVolume(data: Extract<DeviceCommand, { endpoint: "television" }>["data"]) {
    if (!disabled) void press({ endpoint: "television", data });
  }

  async function launch(option: string) {
    if (!option || disabled || launching) return;
    setLaunchStatus("launching");
    const accepted = await submit({ endpoint: "television", data: { action: "app", option } });
    setLaunchStatus(accepted ? undefined : "launchFailed");
  }
  return (
    <div className="space-y-3">
      {(television.volume_step || muted !== null) && <div className="flex flex-wrap gap-2">
        {television.volume_step && (
          <>
            <Button type="button" variant="outline" size="sm" aria-disabled={disabled}
              className="min-h-11 flex-1 justify-center aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
              onClick={() => changeVolume({ action: "volume_down" })}>
              <Volume1 aria-hidden />{copy.down}
            </Button>
            <Button type="button" variant="outline" size="sm" aria-disabled={disabled}
              className="min-h-11 flex-1 justify-center aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
              onClick={() => changeVolume({ action: "volume_up" })}>
              <Volume2 aria-hidden />{copy.up}
            </Button>
          </>
        )}
        {muted !== null && (
          <Button type="button" variant="outline" size="sm" aria-disabled={disabled}
            className="min-h-11 flex-1 justify-center aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
            onClick={() => changeVolume({ action: "mute", muted: !muted })}>
            <VolumeX aria-hidden />{muted ? copy.unmute : copy.mute}
          </Button>
        )}
      </div>}
      {television.remote != null && (
        <TelevisionRemote copy={details.remote} offline={offline || !television.remote} busy={busy || pressing} submit={press} />
      )}
      {television.apps.length > 0 && (
        <div className="space-y-2">
          {television.apps.length <= 2 ? (
            <div className={television.apps.length === 2 ? "grid grid-cols-2 gap-2" : "grid"}
              role="group" aria-label={copy.apps}>
              {television.apps.map(option => (
                <Button key={option} type="button" variant="outline" aria-disabled={disabled || launching}
                  className="min-h-14 min-w-0 justify-center gap-2 whitespace-normal rounded-xl px-2 text-center aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
                  onClick={() => void launch(option)}>
                  <AppIcon name={option} />
                  <span className="text-xs">{option}</span>
                </Button>
              ))}
            </div>
          ) : (
            <form className="space-y-2" onSubmit={(event) => {
              event.preventDefault();
              void launch(app);
            }}>
              <label className="block space-y-1 text-sm text-theme-secondary">
                <span>{copy.apps}</span>
                <select className="block w-full rounded-md border border-theme bg-theme-surface px-2 py-2 text-theme-primary"
                  value={app} disabled={disabled} onChange={(event) => {
                    setSelectedApp(event.target.value);
                    setLaunchStatus(undefined);
                  }}>
                  <option value="" disabled>{copy.choose}</option>
                  {television.apps.map(option => <option key={option} value={option}>{option}</option>)}
                </select>
              </label>
              <Button type="submit" variant="outline" aria-disabled={!app || disabled || launching}
                className="min-h-11 aria-disabled:cursor-not-allowed aria-disabled:opacity-60">
                {copy.launch}
              </Button>
            </form>
          )}
          <p role="status" className={launching ? "sr-only" : "text-sm text-theme-secondary empty:sr-only"}>
            {launchStatus && copy[launchStatus]}
          </p>
        </div>
      )}
      {television.music && (
        <Button type="button" variant="outline" size="sm" disabled={disabled}
          className="min-h-11 w-full justify-start whitespace-normal rounded-lg text-start"
          onClick={() => void submit({ endpoint: "television", data: { action: "music" } })}>
          <Music aria-hidden />{copy.music}
        </Button>
      )}
      {television.youtube_link && <YouTubeLink copy={copy.youtube} disabled={disabled} submit={submit} />}
    </div>
  );
}


function YouTubeLink({ copy, disabled, submit }: {
  copy: DetailsCopy["television"]["youtube"];
  disabled: boolean;
  submit: (command: DeviceCommand) => Promise<boolean | undefined>;
}) {
  const [url, setUrl] = useState("");
  const [status, setStatus] = useState<"sending" | "failed">();
  const busy = disabled || status === "sending";

  return (
    <details className="rounded-lg border border-theme p-3">
      <summary className="cursor-pointer text-sm font-medium text-theme-primary">{copy.title}</summary>
      <form className="mt-3 space-y-2" onSubmit={async (event) => {
        event.preventDefault();
        if (busy || !url.trim()) return;
        setStatus("sending");
        const accepted = await submit({
          endpoint: "television", data: { action: "youtube_link", url: url.trim() },
        });
        setStatus(accepted ? undefined : "failed");
      }}>
        <label className="block space-y-1 text-sm text-theme-secondary">
          <span>{copy.label}</span>
          <input type="url" required maxLength={2048} value={url} readOnly={busy}
            autoCapitalize="off" autoCorrect="off" spellCheck={false}
            placeholder="https://youtu.be/…"
            className="block w-full rounded-md border border-theme bg-theme-surface px-2 py-2 text-base text-theme-primary"
            onChange={(event) => {
              setUrl(event.target.value);
              setStatus(undefined);
            }} />
        </label>
        <Button type="submit" variant="outline" aria-disabled={busy || !url.trim()}
          className="min-h-11 aria-disabled:cursor-not-allowed aria-disabled:opacity-60">
          {copy.play}
        </Button>
        <p role="status" className={status === "sending" ? "sr-only" : "text-sm text-theme-secondary empty:sr-only"}>{status && copy[status]}</p>
      </form>
    </details>
  );
}
