"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export type CameraSourceState = {
  available: boolean | null;
  enabled: boolean | null;
  streaming: boolean;
  frame_age_seconds: number | null;
  reason?: string;
};

// State comes from the provider's cache. Streaming clients never rediscover hardware.
export function useCameraFeed<T>(enabled: boolean, endpoint: string, socketPath: string,
  parse: (value: unknown) => T | null, clearOnDisconnect = false) {
  const [state, setState] = useState<T | null>();
  const revision = useRef(0);
  const httpRevision = useRef(0);
  const lastHttpResult = useRef(0);
  const [denied, setDenied] = useState(false);
  const [fresh, setFresh] = useState(false);
  const socketCurrent = useRef(false);
  const permissionDenied = useRef(false);
  const onSnapshot = useRef<(value: T | null) => void>(() => {});
  const update = useCallback((value: T | null) => {
    ++revision.current;
    setState(value);
    setFresh(value !== null);
  }, []);
  const refresh = useCallback(async (discover = false) => {
    const request = ++httpRevision.current;
    const snapshot = revision.current;
    try {
      const response = await fetch(endpoint + (discover ? "?refresh=true" : ""), { cache: "no-store", signal: AbortSignal.timeout(6000) });
      const unauthorized = response.status === 401 || response.status === 403;
      const value = response.ok ? parse(await response.json()) : response.status === 404 || unauthorized ? null : undefined;
      if (request < lastHttpResult.current) return undefined;
      if (value !== undefined) {
        lastHttpResult.current = request;
        // Authorization is independent of the order of WebSocket snapshots.
        permissionDenied.current = unauthorized;
        setDenied(unauthorized);
        if (!unauthorized && snapshot !== revision.current) return undefined;
        setState(value);
        setFresh(value !== null);
        onSnapshot.current(value);
      } else if (request === httpRevision.current && snapshot === revision.current && !socketCurrent.current) {
        setFresh(false);
      }
      return value;
    } catch {
      if (request === httpRevision.current && snapshot === revision.current && !socketCurrent.current) setFresh(false);
      return undefined;
    }
  }, [endpoint, parse]);

  useEffect(() => {
    if (!enabled) return;
    let source: WebSocket | undefined;
    let connected = false;
    let alive = true;
    let missing = false;
    let reading = false;
    let retry: number | undefined;
    let delay = 5000;

    function close() {
      connected = false;
      socketCurrent.current = false;
      if (!source) return;
      source.onmessage = source.onerror = source.onclose = null;
      source.close();
      source = undefined;
    }

    function subscribe() {
      if (!alive || missing || source || retry !== undefined || typeof WebSocket === "undefined") return;
      const address = new URL(socketPath, window.location.href);
      address.protocol = address.protocol === "https:" ? "wss:" : "ws:";
      function reconnect() {
        const hadSnapshot = connected;
        close();
        if (!alive || missing || retry !== undefined) return;
        if (hadSnapshot) {
          setFresh(false);
          if (clearOnDisconnect) update(null);
        }
        retry = window.setTimeout(() => { retry = undefined; subscribe(); }, delay);
        delay = Math.min(delay * 2, 30000);
      }
      try {
        source = new WebSocket(address.href);
      } catch {
        reconnect();
        return;
      }
      const connection = source;
      source.onmessage = event => {
        if (!alive || source !== connection || permissionDenied.current) return;
        try {
          const parsed = parse(JSON.parse(event.data));
          if (parsed !== null) {
            connected = true;
            socketCurrent.current = true;
            delay = 5000;
            update(parsed);
          }
        } catch { /* Wait for another valid state snapshot. */ }
      };
      source.onerror = source.onclose = () => { if (source === connection) reconnect(); };
    }

    onSnapshot.current = value => {
      if (!alive) return;
      missing = value === null;
      if (missing) {
        close();
        window.clearTimeout(retry);
        retry = undefined;
      } else {
        subscribe();
      }
    };

    async function read(force = false) {
      if (reading || (!force && (missing || connected))) return;
      reading = true;
      try { await refresh(); } finally { reading = false; }
    }

    void read();
    const timer = window.setInterval(() => {
      if (!connected && document.visibilityState !== "hidden") void read();
    }, 5000);
    function updateVisibility() {
      if (document.visibilityState === "visible") void read(true);
    }
    document.addEventListener("visibilitychange", updateVisibility);
    return () => {
      alive = false;
      onSnapshot.current = () => {};
      ++revision.current;
      lastHttpResult.current = ++httpRevision.current;
      close();
      window.clearTimeout(retry);
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", updateVisibility);
    };
  }, [enabled, socketPath, parse, refresh, update, clearOnDisconnect]);
  return { state, fresh, update, refresh, denied };
}

export function currentCameraSource<T extends CameraSourceState>(state: T, fresh: boolean): T {
  return fresh ? state : { ...state, streaming: false, frame_age_seconds: null, reason: "status_stale" };
}

export type WifiCameraState = CameraSourceState & {
  entity_id: string;
  active: boolean;
  managed?: boolean;
};

export function parseWifiCameraStates(value: unknown): WifiCameraState[] | null {
  if (!Array.isArray(value)) return null;
  return value.filter((row): row is WifiCameraState => Boolean(row && typeof row.entity_id === "string" && typeof row.streaming === "boolean"));
}
