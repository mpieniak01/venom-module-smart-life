import { Bookmark, Check, Film, Play, Star } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";

import type { Copy } from "./copy";
import { field, type Edit, type Library, type Offer, type Title } from "./types";

type Props = {
  title: Title;
  library: Library;
  copy: Copy;
  disabled: boolean;
  connected: boolean;
  edit: (change: Edit) => void;
  play: (provider: number, scene: boolean) => Promise<"app" | "title" | "sceneFailed" | undefined>;
};

function Offers({ title, library, copy, disabled, connected, play }: Props) {
  const [provider, setProvider] = useState<number>();
  const [scene, setScene] = useState(false);
  const [message, setMessage] = useState<"app" | "title" | "sceneFailed" | "playError">();
  const offers = title.offers.filter((o, i, all) => library.subscriptions.includes(o.provider_id)
    && all.findIndex(item => item.provider_id === o.provider_id) === i);
  const offer = offers.find(o => o.provider_id === provider) ?? offers[0];
  const name = (o: Offer) => library.providers.find(p => p.id === o.provider_id)?.name;
  if (!title.available || !offer) return <p className="text-sm text-theme-secondary">{copy.unavailable}</p>;

  return <div className="space-y-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      {offers.length > 1 ? <select aria-label={copy.provider} className={field + " max-w-full text-sm"}
        value={offer.provider_id} onChange={event => {
          setProvider(Number(event.target.value));
          setMessage(undefined);
        }} disabled={disabled}>
        {offers.map(o => <option key={o.provider_id} value={o.provider_id}>{name(o)}</option>)}
      </select> : <strong className="text-sm">{name(offer)}</strong>}
      {connected && library.scene_available && <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={scene} onChange={e => setScene(e.target.checked)} />
        {copy.scene}
      </label>}
    </div>
    <p className="text-xs text-theme-secondary empty:hidden">
      {[offer.quality, offer.audio?.length && copy.audio + " · " + offer.audio.join(", "),
        offer.subtitles?.length && copy.subtitles + " · " + offer.subtitles.join(", ")].filter(Boolean).join(" / ")}
    </p>
    <Button className="w-full" disabled={disabled || !connected}
      onClick={async () => {
        setMessage(undefined);
        setMessage(await play(offer.provider_id, scene && library.scene_available) ?? "playError");
      }}>
      <Play size={16} aria-hidden />{connected ? copy.play : copy.noTv}
    </Button>
    {message && <p role="status" className="text-sm">{copy[message]}</p>}
  </div>;
}

export function TitleCard(props: Props) {
  const { title, copy, disabled, edit } = props;
  const [imageError, setImageError] = useState(false);
  const actors = Array.from(new Set([...Object.keys(title.roles ?? {}), ...title.cast ?? []]));
  const [selected, setSelected] = useState("");
  const actor = actors.includes(selected) ? selected : actors[0];
  const role = title.roles?.[actor];
  const character = role?.character || title.characters?.[actor];
  return <article aria-label={title.title}
    className="flex min-w-0 flex-col gap-3 rounded-2xl border border-theme bg-theme-surface p-3 text-theme-primary">
    <div className="flex gap-3">
      <div className="grid aspect-[2/3] w-1/3 shrink-0 place-items-center self-start overflow-hidden rounded-xl bg-theme-overlay">
        {title.poster && !imageError ?
          // eslint-disable-next-line @next/next/no-img-element
          <img alt="" src={title.poster} loading="lazy" referrerPolicy="no-referrer"
            className="size-full object-cover" onError={() => setImageError(true)} />
          : <Film className="text-theme-muted" size={26} aria-hidden />}
      </div>
      <div className="min-w-0 space-y-2 [overflow-wrap:anywhere]">
        <h3 className="text-lg font-semibold leading-tight">{title.title}</h3>
        <p className="text-xs text-theme-secondary">{[title.year, title.runtime && `${title.runtime} min`, ...title.genres].filter(Boolean).join(" · ")}</p>
        {title.vote > 0 && <p className="flex items-center gap-1 text-xs text-theme-secondary">
          <Star className="text-amber-400" size={14} aria-hidden /> TMDB {title.vote.toFixed(1)}/10
        </p>}
        {title.watched && <span className="inline-flex items-center gap-1 text-xs">
          <Check size={14} aria-hidden />{copy.watched}
        </span>}
      </div>
    </div>
    {(title.overview || title.reason) && <details className="text-sm text-theme-secondary">
      <summary className="cursor-pointer">{copy.details}</summary>
      {title.reason && <p className="mt-2 font-medium text-theme-primary">{title.reason}</p>}
      <p className="mt-2">{title.overview}</p>
    </details>}
    <div className="mt-auto space-y-3">
      <Offers {...props} />
      <div className="flex flex-wrap gap-1">
        <Button size="sm" variant="subtle" disabled={disabled} aria-pressed={title.watchlist}
          onClick={() => edit({ watchlist: !title.watchlist })}>
          <Bookmark size={14} fill={title.watchlist ? "currentColor" : "none"} aria-hidden />
          {title.watchlist ? copy.remove : copy.add}
        </Button>
        <Button size="sm" variant="subtle" disabled={disabled} aria-pressed={title.watched}
          onClick={() => edit({ watched: !title.watched })}>
          <Check size={14} aria-hidden />{title.watched ? copy.watched : copy.mark}
        </Button>
      </div>
      <div role="group" aria-label={copy.rate}>
        <div className="mb-1 flex min-h-8 flex-wrap items-center justify-between gap-1 text-sm">
          <span>{copy.rate}{title.rating != null && <strong> {title.rating}/10</strong>}</span>
          {title.rating != null && <Button variant="ghost" size="xs" disabled={disabled}
            onClick={() => edit({ rating: null })}>{copy.clear}</Button>}
        </div>
        <div className="grid grid-cols-10 gap-0.5">
          {Array.from({ length: 10 }, (_, i) => i + 1).map(rating =>
            <button type="button" key={rating} disabled={disabled} aria-pressed={title.rating === rating}
              onClick={() => edit({ rating })}
              className="min-h-10 rounded-md bg-theme-overlay text-sm font-medium hover:ring-1 hover:ring-cyan-400 aria-pressed:bg-cyan-300 aria-pressed:text-slate-950">
              {rating}
            </button>)}
        </div>
      </div>
      {actors.length > 0 && <details className="rounded-xl border border-theme p-2 text-sm">
        <summary className="cursor-pointer font-medium">
          {copy.roles} · {Object.keys(title.roles ?? {}).length}/{actors.length}
        </summary>
        <select aria-label={copy.roles} className={field + " mt-2 w-full min-w-0"}
          value={actor} onChange={event => setSelected(event.target.value)}>
          {actors.map(name => <option key={name} value={name}>
            {name}{title.roles?.[name] ? " · " + title.roles[name].rating + "/10" : ""}
          </option>)}
        </select>
        {character && <p className="mt-1 text-xs text-theme-secondary">{character}</p>}
        <div role="group" aria-label={actor} className="mt-2 grid grid-cols-5 gap-1">
          {Array.from({ length: 10 }, (_, i) => i + 1).map(rating =>
            <button type="button" key={rating} disabled={disabled}
              aria-pressed={role?.rating === rating}
              onClick={() => { setSelected(actor); edit({ actor, rating }); }}
              className="min-h-10 rounded-md bg-theme-overlay aria-pressed:bg-cyan-300 aria-pressed:text-slate-950">
              {rating}
            </button>)}
        </div>
        {role && <Button variant="ghost" size="xs" disabled={disabled}
          onClick={() => { setSelected(actor); edit({ actor, rating: null }); }}>{copy.clear}</Button>}
      </details>}
    </div>
  </article>;
}
