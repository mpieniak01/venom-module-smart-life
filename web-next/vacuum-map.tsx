"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronRight, Map as MapIcon, Minus, Plus, RefreshCw, Route, Scan } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { api } from "./devices";

type Point = [number, number];
type Plan = {
  width: number; height: number; step: number; grid: string;
  rooms: { id: number; name: string; center: Point | null }[];
  route: Point[][]; robot: Point | null; dock: Point | null;
};

const labels = {
  pl: ["Pobierz mapę", "Pobieranie…", "Odśwież mapę", "Trasa", "Robot", "Stacja", "Cały plan", "Powiększ", "Pomniejsz", "Mapa sprzątania", "Zaloguj ponownie Xiaomi Home na komputerze.", "Nie udało się pobrać mapy.", "Brak trasy", "Ostatni zapis", "Pobrano"],
  en: ["Load map", "Loading…", "Refresh map", "Route", "Robot", "Dock", "Fit map", "Zoom in", "Zoom out", "Cleaning map", "Sign in to Xiaomi Home again on the computer.", "Map download failed.", "No route", "Last snapshot", "Fetched"],
  de: ["Karte laden", "Laden…", "Aktualisieren", "Route", "Roboter", "Station", "Gesamtansicht", "Vergrößern", "Verkleinern", "Reinigungskarte", "Am Computer erneut bei Xiaomi Home anmelden.", "Karte konnte nicht geladen werden.", "Keine Route", "Letzter Stand", "Abgerufen"],
};
const colors = ["#4079ac", "#287e78", "#7056ae", "#a46a42", "#9d527f", "#396699"];
const button = "inline-flex min-h-11 min-w-11 items-center justify-center gap-1 rounded-xl border border-theme px-2 text-sm disabled:opacity-50";
const fit = { zoom: 1, x: 0, y: 0 };

function tiles(plan: Plan) {
  const pixels = atob(plan.grid);
  const paths = new Map<number, string>();
  for (let i = 0; i < pixels.length;) {
    const cell = pixels.charCodeAt(i);
    const x = i % plan.width;
    let length = 1;
    while (x + length < plan.width && pixels.charCodeAt(i + length) === cell) length++;
    if (cell) {
      const row = Math.floor(i / plan.width);
      paths.set(cell, (paths.get(cell) ?? "") + "M" + x + " " + row + "h" + length + "v1h-" + length + "Z");
    }
    i += length;
  }
  return Array.from(paths);
}

function Floor({ plan, t }: { plan: Plan; t: string[] }) {
  const [route, setRoute] = useState(true);
  const [room, select] = useState<number>();
  const [wide, setWide] = useState(() => window.innerWidth >= 640);
  const [view, move] = useState(fit);
  const drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const cells = useMemo(() => tiles(plan), [plan]);
  const { width, height } = plan;
  const w = wide ? height : width;
  const h = wide ? width : height;
  const project = ([x, y]: Point): Point => wide ? [y, x] : [x, height - y];
  const transform = wide ? "matrix(0 1 1 0 0 0)" : "matrix(1 0 0 -1 0 " + height + ")";
  const size = wide ? 5 : 6;
  useEffect(() => {
    const resize = () => {
      if ((window.innerWidth >= 640) !== wide) {
        setWide(!wide);
        move(fit);
        select(undefined);
      }
    };
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, [wide]);
  function adjust(zoom: number, x: number, y: number) {
    const clamp = (v: number, span: number) => Math.sign(v) * Math.min(Math.abs(v), span * (1 - 1 / zoom) / 2);
    move({ zoom, x: clamp(x, w), y: clamp(y, h) });
  }
  function focus(id?: number) {
    const center = plan.rooms.find(r => r.id === id)?.center;
    if (!center || room === id) { select(undefined); move(fit); return; }
    const [x, y] = project(center);
    select(id);
    adjust(1.75, x - w / 2, y - h / 2);
  }
  const spanX = (w + 16) / view.zoom;
  const spanY = (h + 16) / view.zoom;
  const marker = (p: Point, station: boolean) => {
    const [x, y] = project(p);
    return <g transform={`translate(${x} ${y}) scale(${size / view.zoom})`}>
      <title>{t[station ? 5 : 4]}</title>
      {station ? <rect x="-1.35" y="-1.35" width="2.7" height="2.7" rx=".45" fill="#fbbf24" stroke="#131d29" strokeWidth=".24" /> :
        <circle r="1" fill="#34d399" stroke="#fff" strokeWidth=".25" />}
      <circle r=".35" fill="#081925" />
    </g>;
  };
  return <>
    <svg role="img" aria-label={t[9]} viewBox={[(w-spanX)/2+view.x, (h-spanY)/2+view.y, spanX, spanY].join(" ")}
      style={{ display: "block", width: "100%", height: wide ? "min(43dvh, 360px)" : "clamp(220px, 41dvh, 460px)", background: "#081321", borderRadius: 14, touchAction: view.zoom > 1 ? "none" : "pan-y", cursor: view.zoom > 1 ? "grab" : "default" }}
      onPointerDown={e => {
        if (view.zoom === 1) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        drag.current = { x: e.clientX, y: e.clientY, left: view.x, top: view.y };
      }}
      onPointerMove={e => {
        const d = drag.current;
        if (!d) return;
        const scale = e.currentTarget.getScreenCTM()?.a || 1;
        adjust(view.zoom, d.left - (e.clientX-d.x)/scale, d.top - (e.clientY-d.y)/scale);
      }}
      onLostPointerCapture={() => { drag.current = null; }}>
      <g transform={transform}>
        <g shapeRendering="crispEdges">
          {cells.map(([id, path]) => {
            const index = plan.rooms.findIndex(r => r.id === id);
            return <path key={id} d={path} fill={index >= 0 ? colors[index % colors.length] : id > 63 ? "#b3c4d7" : "#33475d"}
              opacity={room && index >= 0 && id !== room ? .45 : 1}
              onClick={view.zoom === 1 && index >= 0 ? () => focus(id) : undefined} />;
          })}
        </g>
        {route && <g pointerEvents="none" fill="none" stroke="#fff" strokeWidth={.7 / Math.sqrt(view.zoom)} strokeLinejoin="round" strokeLinecap="round">
          {plan.route.map((line, i) => line.length > 1 ? <polyline key={i} points={line.join(" ")} /> :
            <circle key={i} cx={line[0][0]} cy={line[0][1]} r=".35" />)}
        </g>}
      </g>
      {plan.rooms.map(({ center, id }, i) => {
        if (!center) return null;
        const [x,y] = project(center);
        return <g key={id} transform={`translate(${x} ${y}) scale(${size / view.zoom})`} pointerEvents="none">
          <circle r="1.08" fill="#0b1626" stroke="#ffffff99" strokeWidth=".1" />
          <text y=".43" textAnchor="middle" fill="white" fontSize="1.3" fontWeight="bold">{i+1}</text>
        </g>;
      })}
      {plan.dock && marker(plan.dock,true)}
      {plan.robot && marker(plan.robot,false)}
    </svg>
    <div className="flex items-center justify-between gap-1">
      <button type="button" className={button} aria-pressed={route && !!plan.route.length} disabled={!plan.route.length} onClick={() => setRoute(!route)}
        style={{background: route && plan.route.length ? "#574294" : undefined, color: route && plan.route.length ? "white" : undefined}}>
        <Route size={16} />{plan.route.length ? t[3] : t[12]}
      </button>
      <div className="flex gap-1">
        <button type="button" className={button} aria-label={t[8]} disabled={view.zoom <= 1} onClick={() => view.zoom <= 1.5 ? focus() : adjust(view.zoom-.5,view.x,view.y)}><Minus size={18}/></button>
        <button type="button" className={button} aria-label={t[6]} onClick={() => focus()}><Scan size={18}/></button>
        <button type="button" className={button} aria-label={t[7]} disabled={view.zoom >= 4} onClick={() => adjust(Math.min(4,view.zoom+.5),view.x,view.y)}><Plus size={18}/></button>
      </div>
    </div>
    <div className="flex flex-wrap gap-1">
      {plan.rooms.map((r,i) => <button type="button" key={r.id} className={button} onClick={() => focus(r.id)} aria-pressed={room === r.id}
        style={{borderColor: room === r.id ? colors[i%colors.length] : undefined, overflowWrap:"anywhere"}}>
        <span className="rounded-full text-xs text-white" style={{background:colors[i%colors.length], minWidth:21, lineHeight:"21px"}}>{i+1}</span>{r.name}
      </button>)}
    </div>
    <div className="flex flex-wrap items-center gap-3 text-xs text-theme-secondary">
      {plan.robot && <span><span style={{color:"#34d399"}}>●</span> {t[4]}</span>}
      {plan.dock && <span><span style={{color:"#fbbf24"}}>■</span> {t[5]}</span>}
      <span>{t[13]}</span>
    </div>
  </>;
}

export function supportsVacuumMap(entity: string) {
  return /^vacuum\.xiaomi_(?:de|us|cn|ru|sg|tw|in|i2)_[0-9]+_ov51gl$/.test(entity);
}

type MapProps = { entity: string; language: string };

export function HomeMapButton({ entity, language, name }: MapProps & { name: string }) {
  const title = language === "pl" ? "Mapa domu" : language === "de" ? "Wohnungskarte" : "Home map";
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <button type="button" className="mt-3 flex min-h-11 w-full items-center gap-3 rounded-xl border border-teal-500/30 bg-teal-500/10 px-3 text-sm font-semibold text-theme-primary transition-colors hover:bg-teal-500/20 focus-visible:outline-2 focus-visible:outline-teal-500">
          <MapIcon size={19} className="text-teal-500" aria-hidden />
          {title}
          <ChevronRight size={17} className="ml-auto text-theme-secondary" aria-hidden />
        </button>
      </DialogTrigger>
      <DialogContent style={{
        padding: "clamp(12px, 3vw, 24px)", gap: "10px", gridTemplateColumns: "minmax(0, 1fr)",
        width: "calc(100% - 2rem)", maxWidth: "49rem", maxHeight: "90dvh", overflowY: "auto",
        backgroundColor: "var(--bg-base, #031627)", borderColor: "var(--ui-border)",
      }}>
        <DialogHeader className="pr-6">
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription className="sr-only">{name}</DialogDescription>
        </DialogHeader>
        {open && <VacuumMap entity={entity} language={language} autoLoad />}
      </DialogContent>
    </Dialog>
  );
}

export function VacuumMap({ entity, language, autoLoad = false }: MapProps & { autoLoad?: boolean }) {
  const t = labels[language as keyof typeof labels] ?? labels.en;
  const [result, setResult] = useState<{plan: Plan; time: Date}>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<number>();
  const active = useRef<AbortController | null>(null);
  const load = useCallback(async () => {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError(undefined);
    try {
      const response = await fetch(api + "/devices/" + encodeURIComponent(entity) + "/map", { cache: "no-store", signal: controller.signal });
      if (!response.ok) { setError(response.status === 409 ? 10 : 11); return; }
      const plan: Plan = await response.json();
      setResult({ plan, time: new Date() });
    } catch { if (!controller.signal.aborted) setError(11); }
    finally { active.current = null; setBusy(false); }
  }, [entity]);
  useEffect(() => {
    // Defer until mount is confirmed, including React Strict Mode's effect replay.
    let mounted = true;
    if (autoLoad) queueMicrotask(() => { if (mounted) void load(); });
    return () => {
      mounted = false;
      active.current?.abort();
    };
  }, [autoLoad, load]);
  return <section className="grid min-w-0 gap-2" aria-label={t[9]}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <button type="button" className={button} disabled={busy} onClick={load}>
        {result ? <RefreshCw size={16}/> : <MapIcon size={16}/>} {busy ? t[1] : result ? t[2] : t[0]}
      </button>
      {result && <span className="text-xs text-theme-secondary">{t[14]} {result.time.toLocaleTimeString(language)}</span>}
    </div>
    {error && <p role="alert" className="text-sm text-amber-500">{t[error]}</p>}
    {result && <Floor key={[result.plan.width, result.plan.height, result.plan.step].join(":")} plan={result.plan} t={t}/>}
  </section>;
}
