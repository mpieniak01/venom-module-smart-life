"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";

const endpoint = "/api/loona/v1/reservation";

type Phase = "unavailable" | "available" | "other" | "reserving" | "reserved" | "releasing" | "lost";
type Reservation = { phase: Phase; generation: number };

const copy = {
  pl: {
    phase: { unavailable: "Moduł Loony niedostępny", available: "Wolna", other: "Aktywna osobna sesja pilota",
      reserving: "Rezerwowanie…", reserved: "Zarezerwowana", releasing: "Zwalnianie…", lost: "Rezerwacja utracona" },
    checking: "Sprawdzanie stanu…", reserve: "Zarezerwuj", release: "Zwolnij", stop: "STOP",
    releaseHint: "Po zwolnieniu Loona może wrócić do autonomii.",
    show: "Otwórz podgląd", hide: "Zamknij podgląd", video: "Podgląd Loony",
    failed: "Nie udało się wykonać polecenia.",
  },
  en: {
    phase: { unavailable: "Loona module unavailable", available: "Available", other: "Separate pilot session active",
      reserving: "Reserving…", reserved: "Reserved", releasing: "Releasing…", lost: "Reservation lost" },
    checking: "Checking status…", reserve: "Reserve", release: "Release", stop: "STOP",
    releaseHint: "Loona may return to autonomous mode when released.",
    show: "Open preview", hide: "Close preview", video: "Loona preview",
    failed: "Could not execute the command.",
  },
  de: {
    phase: { unavailable: "Loona-Modul nicht verfügbar", available: "Frei", other: "Separate Pilotsitzung aktiv",
      reserving: "Wird reserviert…", reserved: "Reserviert", releasing: "Wird freigegeben…", lost: "Reservierung verloren" },
    checking: "Status wird geprüft…", reserve: "Reservieren", release: "Freigeben", stop: "STOPP",
    releaseHint: "Nach der Freigabe kann Loona in den autonomen Modus zurückkehren.",
    show: "Vorschau öffnen", hide: "Vorschau schließen", video: "Loona-Vorschau",
    failed: "Der Befehl konnte nicht ausgeführt werden.",
  },
} as const;

type StopOperation = { id: string; state: string; detail?: string | null };

async function waitForStop(operation: StopOperation, fallback: string) {
  const signal = AbortSignal.timeout(15000);
  const url = "/api/loona/v1/operations/" + encodeURIComponent(operation.id);
  let current = operation;
  while (current.state !== "completed") {
    if (current.state === "failed" || current.state === "cancelled") throw new Error(current.detail || fallback);
    await new Promise(resolve => setTimeout(resolve, 300));
    const response = await fetch(url, { cache: "no-store", signal });
    if (!response.ok) throw new Error(fallback);
    current = await response.json();
  }
}

export function LoonaReservationControls({ language }: { language: keyof typeof copy }) {
  const t = copy[language];
  const [reservation, setReservation] = useState<Reservation>();
  const phase = reservation?.phase;
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState(false);
  const revision = useRef(0);

  useEffect(() => {
    const lifetime = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      const current = revision.current;
      try {
        const response = await fetch(endpoint, { cache: "no-store",
          signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(4500)]) });
        const updated: Reservation = response.ok ? await response.json() : { phase: "unavailable", generation: 0 };
        if (!lifetime.signal.aborted && current === revision.current) {
          setReservation(updated);
          if (updated.phase !== "reserved") setPreview(false);
        }
        if (response.status === 404) return;
      } catch {
        if (!lifetime.signal.aborted && current === revision.current) {
          setReservation({ phase: "unavailable", generation: 0 });
          setPreview(false);
        }
      }
      if (!lifetime.signal.aborted) timer = setTimeout(() => void read(), 1200);
    }
    void read();
    return () => {
      lifetime.abort();
      clearTimeout(timer);
    };
  }, []);

  async function send(action: "reserve" | "release" | "stop") {
    ++revision.current;
    setPending(true);
    setError("");
    try {
      const stop = action === "stop";
      const url = stop ? "/api/loona/v1/stop" : action === "release" ? endpoint + "?generation=" + reservation?.generation : endpoint;
      const response = await fetch(url, {
        method: action === "release" ? "DELETE" : "POST", cache: "no-store", signal: AbortSignal.timeout(4500),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : t.failed);
      if (stop) await waitForStop(result, t.failed);
      else setReservation(result);
      if (action === "release") setPreview(false);
    } catch (problem) {
      setError(problem instanceof Error && problem.name === "Error" ? problem.message : t.failed);
    } finally {
      ++revision.current;
      setPending(false);
    }
  }

  return <div className="space-y-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h3><Link href="/loona" prefetch={false} className="font-medium text-theme-primary underline underline-offset-4">Loona</Link></h3>
        <p className="text-theme-secondary" role="status">{phase ? t.phase[phase] : t.checking}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {(phase === "available" || phase === "lost") &&
          <Button type="button" size="sm" variant="outline" disabled={pending} onClick={() => void send("reserve")}>{t.reserve}</Button>}
        {(phase === "reserving" || phase === "reserved") && <>
          <Button type="button" size="sm" variant="outline" title={t.releaseHint} disabled={pending}
            onClick={() => void send("release")}>{t.release}</Button>
          <Button type="button" size="sm" variant="outline" disabled={pending} onClick={() => void send("stop")}>{t.stop}</Button>
        </>}
        {phase === "reserved" && <Button type="button" size="sm" variant="outline" onClick={() => setPreview(!preview)}>
          {preview ? t.hide : t.show}
        </Button>}
      </div>
    </div>
    {error && <p className="text-theme-secondary" role="alert">{error}</p>}
    {preview && phase === "reserved" && <iframe src="/loona?preview=1" title={t.video}
      className="h-[min(34rem,70dvh)] w-full rounded-xl border border-theme" />}
  </div>;
}
