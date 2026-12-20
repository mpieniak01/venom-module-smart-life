"use client";

import { Pause, Play, RefreshCw, Search } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

import { PanelPlaceholder } from "../panel-placeholder";
import { api } from "../devices";
import { TitleCard } from "./card";
import { copyFor, type Copy } from "./copy";
import { DownloadHistory, type DownloadDay } from "./download-history";
import { Settings } from "./settings";
import { field, sections, type Edit, type Library, type Section, type Title } from "./types";

async function request<T>(path: string, method = "GET", data?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(api + "/smart-tv" + path, {
    method, cache: "no-store", signal,
    ...(data === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }),
  });
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

type CatalogPage = Pick<Library, "catalog" | "cursor">;

async function readLibrary(depth: number, signal?: AbortSignal) {
  const data = await request<Library>("/state?compact=true", "GET", undefined, signal);
  // Offers can expire anywhere in the catalog. Rebuild only pages currently on screen.
  while (data.cursor && data.catalog.length < depth) {
    const page = await request<CatalogPage>("/catalog?before=" + data.cursor, "GET", undefined, signal);
    data.catalog.push(...page.catalog);
    data.cursor = page.cursor;
  }
  return data;
}

type Stats = {
  status: "idle" | "running" | "waiting" | "stopping" | "paused" | "limited" | "complete" | "retry";
  paused: boolean;
  total: number;
  movies: number;
  series: number;
  added: number;
  requests: number;
  pages: number;
  history?: DownloadDay[];
};

function Downloads({ copy }: { copy: Copy }) {
  const [stats, setStats] = useState<Stats>();
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (saving) return;
    const controller = new AbortController();
    async function read() {
      try {
        const data = await request<Stats>("/downloads", "GET", undefined, controller.signal);
        if (!controller.signal.aborted) {
          setStats(data);
          setFailed(false);
        }
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      }
    }
    void read();
    const timer = window.setInterval(read, 10000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [saving]);

  async function toggle() {
    if (!stats) return;
    setSaving(true);
    try {
      setStats(await request<Stats>("/downloads", "PUT", { paused: !stats.paused }));
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  }

  return <section aria-label={copy.downloads} className="space-y-3 rounded-2xl border border-theme bg-theme-surface p-4 text-sm">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h3 className="font-semibold">{copy.downloads}</h3>
        {stats && <p role="status" className="text-theme-secondary">
          {copy[stats.status === "retry" ? "backoff" : stats.status]}
        </p>}
      </div>
      {stats && <Button variant="outline" disabled={saving} onClick={toggle}>
        {stats.paused ? <Play size={16} aria-hidden /> : <Pause size={16} aria-hidden />}
        {stats.paused ? copy.resume : copy.pause}
      </Button>}
    </div>
    {failed && <p role="alert">{copy.error}</p>}
    {stats && <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
      {([["dbTotal", stats.total], ["dbMovies", stats.movies], ["dbSeries", stats.series],
        ["addedToday", stats.added], ["requestsToday", stats.requests], ["pages", stats.pages]] as const)
        .map(([key, value]) => <div key={key} className="flex flex-col-reverse justify-end">
          <dt className="text-xs text-theme-secondary">{copy[key]}</dt>
          <dd className="text-xl font-semibold tabular-nums">{value}</dd>
        </div>)}
    </dl>}
    {stats?.history?.length ? <DownloadHistory days={stats.history} copy={copy} /> : null}
  </section>;
}

function Credits({ copy }: { copy: Copy }) {
  return <footer className="space-y-1 border-t border-theme pt-3 text-xs text-theme-secondary">
    <div className="flex flex-wrap items-center gap-2">
      <strong>{copy.credits}</strong>
      <a href="https://www.themoviedb.org/" target="_blank" rel="noreferrer">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img width={74} alt="TMDB" referrerPolicy="no-referrer"
          src="https://www.themoviedb.org/assets/v4/logos/v2/blue_short-8e7b30f73a4020692ccca9c88bafe5dcb6f8a62a4c6bc55cd9ba82bb2cd95f6c.svg" />
      </a>
      <span>{copy.availability} · <a className="underline" href="https://www.justwatch.com/pl"
        target="_blank" rel="noreferrer">JustWatch</a></span>
    </div>
    <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
  </footer>;
}

export function SmartTV({ language, deviceId, revision = 0 }: { revision?: number; language: string; deviceId: string }) {
  const copy = copyFor(language);
  const [library, setLibrary] = useState<Library>();
  const [section, setSection] = useState<Section>("recommendations");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<"error" | "importError">();
  const [retry, setRetry] = useState(0);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Title[]>();
  const [limit, setLimit] = useState(18);
  const depth = section === "catalog" && !results ? Math.min(limit, library?.catalog.length ?? 0) : 0;

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function init() {
      const data = await request<Library>("/state?compact=true", "GET", undefined, signal);
      if (signal.aborted) return;
      setLibrary(data);
      if (!data.subscriptions.length) setSection("settings");
      if (data.configured && !data.paused && !data.updating && (data.stale || !data.providers.length)) {
        await request("/sync", "POST", {}, signal);
        const updated = await request<Library>("/state?compact=true", "GET", undefined, signal);
        if (!signal.aborted) setLibrary(updated);
      }
      if (!signal.aborted) setError(undefined);
    }
    void init().catch(() => {
      if (!signal.aborted) setError("error");
    });
    return () => controller.abort();
  }, [retry, revision]);

  useEffect(() => {
    if (!library || pending || error) return;
    // The background crawler can save titles without setting the foreground job flag.
    if (!library.updating && (!library.configured || !library.subscriptions.length)) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const data = await readLibrary(depth, controller.signal);
        if (!controller.signal.aborted) setLibrary(data);
      } catch {
        if (!controller.signal.aborted) setError("error");
      }
    }, library.updating ? 2000 : 15000);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [library, pending, error, depth]);

  async function run(task: () => Promise<void>, failure: "error" | "importError" = "error") {
    setPending(true);
    setError(undefined);
    try {
      await task();
    } catch {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  function navigate(next: Section) {
    setSection(next);
    setQuery("");
    setResults(undefined);
    setLimit(18);
  }

  async function refresh() {
    setLibrary(await request<Library>("/state?compact=true"));
  }

  async function sync() {
    await request("/sync", "POST", {});
    await refresh();
  }

  function showMore() {
    if (section !== "catalog" || results || !library?.cursor || items.length > limit) {
      setLimit(n => n + 18);
      return;
    }
    const before = library.cursor;
    void run(async () => {
      const page = await request<CatalogPage>("/catalog?before=" + before);
      setLibrary(current => current && current.cursor === before
        ? { ...current, cursor: page.cursor, catalog: [...current.catalog, ...page.catalog] }
        : current);
      setLimit(n => n + 18);
    });
  }

  function edit(title: Title, change: Edit) {
    void run(async () => {
      const path = "/titles/" + encodeURIComponent(title.id);
      const patch = "actor" in change
        ? await request<Pick<Title, "roles">>(path + "/role", "PATCH", change)
        : await request(path, "PATCH", change).then(() => change);
      setResults(items => items?.map(item => item.id === title.id ? { ...item, ...patch } : item));
      setLibrary(await readLibrary(depth));
    });
  }

  function search(context: boolean) {
    void run(async () => {
      const q = query.trim();
      const items = context ? await request<Title[]>("/recommendations", "POST", { context: q })
        : await request<Title[]>("/search", "POST", { q });
      setResults(items);
      setLimit(18);
      if (!context) await refresh();
    });
  }

  function download() {
    void run(async () => {
      const data = await request("/export");
      const link = document.createElement("a");
      link.download = "venom-smart-tv.json";
      link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    });
  }

  const items = section === "settings" ? [] : results ?? library?.[section] ?? [];
  const needsPlatforms = !library?.subscriptions.length && ["recommendations", "new", "catalog"].includes(section);
  if (!library && !error) return <PanelPlaceholder />;
  return <div data-smart-life-body className="@container min-w-0 space-y-4 text-theme-primary">
    {error && <div role="alert" className="flex flex-wrap items-center gap-2 text-sm">
      {copy[error]}
      <Button size="sm" variant="outline" onClick={() => {
        setError(undefined);
        setRetry(i => i + 1);
      }}>{copy.retry}</Button>
    </div>}
    {library && <>
      <div className="flex flex-wrap items-center gap-1">
        {sections.map(key => <Button key={key} variant={section === key ? "primary" : "ghost"}
          size="sm" aria-pressed={section === key} disabled={pending} onClick={() => navigate(key)}>
          {copy[key]}
        </Button>)}
        {library.configured && <Button variant="outline" size="sm" title={copy.sync} aria-label={copy.sync}
          className="ml-auto" disabled={pending || library.updating} onClick={() => {
            navigate(section);
            void run(sync);
          }}>
          <RefreshCw size={16} aria-hidden />
        </Button>}
      </div>
      {!library.configured && <p className="text-sm [overflow-wrap:anywhere]">{copy.setup}{" "}
        <a className="underline" href="https://www.themoviedb.org/settings/api" target="_blank" rel="noreferrer">
          TMDB · API Read Access Token
        </a></p>}
      <p role="status" className="text-sm text-theme-secondary empty:hidden">
        {pending || library.updating ? copy.updating : library.stale && library.configured ? copy.stale : null}
      </p>
      {(section === "catalog" || section === "settings") && library.configured &&
        <Downloads copy={copy} />}
      {section === "settings" ? <Settings copy={copy} key={library.subscriptions.join(",")} library={library}
        pending={pending} save={ids => void run(async () => {
          await request("/subscriptions", "PUT", { ids });
          await refresh();
          if (ids.length) navigate("recommendations");
          if (library.configured) await sync();
        })}
        upload={(file, kind, watchlist) => void run(async () => {
          await request("/import", "POST", { content: await file.text(), kind, watchlist });
          await refresh();
        }, "importError")}
        download={download}
        erase={() => void run(async () => {
          await request("/profile", "DELETE");
          await refresh();
        })} /> : <>
        {section === "catalog" && !needsPlatforms && <form className="flex flex-wrap items-center gap-2"
          onSubmit={event => {
            event.preventDefault();
            if (query.trim() && !pending) search(false);
          }}>
          <input className={field + " flex-1 basis-52"} type="search" value={query} aria-label={copy.search}
            placeholder={copy.search} maxLength={120} disabled={pending} onChange={event => {
              setQuery(event.target.value);
              if (!event.target.value) setResults(undefined);
            }} />
          <Button type="submit" disabled={!query.trim() || pending}>
            <Search size={16} aria-hidden />{copy.find}
          </Button>
          <Button variant="outline" disabled={!query.trim() || pending} onClick={() => search(true)}>
            {copy.context}
          </Button>
          {results && <Button variant="ghost" disabled={pending} onClick={() => navigate("catalog")}>
            {copy.reset}
          </Button>}
        </form>}
        {needsPlatforms ? <p>{copy.choose}</p> : !items.length && !library.updating && <p>{copy.empty}</p>}
        <div className={section === "recommendations" || section === "new"
          ? "grid grid-cols-1 gap-3 @[43rem]:grid-cols-2 @[65rem]:grid-cols-3 @[130rem]:grid-cols-6"
          : "grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(min(100%,21rem),1fr))]"}>
          {items.slice(0, limit).map(item => <TitleCard key={item.id} title={item} copy={copy}
            library={library} disabled={pending} connected={Boolean(deviceId)}
            edit={change => edit(item, change)}
            play={async (provider_id, scene) => {
              setPending(true);
              try {
                const response = await request<{ level: "app" | "title"; scene_failed?: boolean }>("/play", "POST", {
                  id: item.id, device_id: deviceId, provider_id, scene,
                });
                return response.scene_failed ? "sceneFailed" : response.level;
              } catch {
                return undefined;
              } finally {
                setPending(false);
              }
            }} />)}
        </div>
        {(items.length > limit || (section === "catalog" && !results && !!library.cursor)) &&
          <Button variant="outline" disabled={pending} onClick={showMore}>
          {copy.more}
        </Button>}
      </>}
    </>}
    <Credits copy={copy} />
  </div>;
}
