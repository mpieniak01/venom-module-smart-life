import { useState } from "react";

import { Button } from "@/components/ui/button";

import type { Copy } from "./copy";
import { field, type Library } from "./types";

type Props = {
  copy: Copy;
  library: Library;
  pending: boolean;
  save: (ids: number[]) => void;
  upload: (file: File, kind: string, watchlist: boolean) => void;
  erase: () => void;
  download: () => void;
};

export function Settings({ copy, library, pending, save, upload, erase, download }: Props) {
  const [selected, setSelected] = useState(library.subscriptions);
  const [kind, setKind] = useState("auto");
  const [list, setList] = useState(false);
  const [file, setFile] = useState<File>();
  const result = library.import_result;
  const disabled = pending || library.updating;
  const tooLarge = file && file.size > 4 * 1024 * 1024;
  return <div className="space-y-5 text-sm text-theme-primary">
    {library.providers.length > 0 && <fieldset className="min-w-0 space-y-3" disabled={disabled}>
      <legend className="text-base font-medium">{copy.providers}</legend>
      <div className="grid max-h-80 gap-2 overflow-auto p-1 [grid-template-columns:repeat(auto-fill,minmax(min(100%,13rem),1fr))]">
        {library.providers.map(p => <label key={p.id}
          className="flex min-h-11 cursor-pointer items-center gap-2 rounded-xl border border-theme bg-theme-surface px-3 has-[:checked]:border-cyan-500">
          <input type="checkbox" className="size-4 shrink-0" checked={selected.includes(p.id)}
            onChange={event => setSelected(event.target.checked ? [...selected, p.id] : selected.filter(id => id !== p.id))} />
          {p.name}
        </label>)}
      </div>
      <Button disabled={disabled} onClick={() => save(selected)}>{copy.save}</Button>
    </fieldset>}
    <fieldset className="min-w-0 space-y-3 rounded-2xl border border-theme p-4" disabled={disabled || !library.configured}>
      <legend className="px-2 text-base font-medium">{copy.file}</legend>
      <div className="flex flex-wrap items-center gap-3">
        <input aria-label={copy.file} type="file" accept=".csv,text/csv" className="max-w-full"
          onChange={event => setFile(event.target.files?.[0])} />
        <select className={field} aria-label={copy.auto} value={kind} onChange={event => setKind(event.target.value)}>
          {(["auto", "movie", "tv"] as const).map(key => <option value={key} key={key}>{copy[key]}</option>)}
        </select>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={list} onChange={event => setList(event.target.checked)} />
          {copy.list}
        </label>
        <Button variant="secondary" disabled={!file || tooLarge} onClick={() => file && upload(file, kind, list)}>
          {copy.upload}
        </Button>
      </div>
      {tooLarge && <p role="alert">{copy.tooLarge}</p>}
      {result && <div>
        <p role="status">{copy.matched} {result.matched}/{result.total}{result.failed && " · " + copy.importError}</p>
        {result.unmatched.length > 0 && <details>
          <summary className="cursor-pointer">{copy.unmatched} ({result.unmatched.length})</summary>
          <ul className="max-h-44 overflow-auto [overflow-wrap:anywhere]">
            {result.unmatched.map((title, i) => <li key={i}>{title}</li>)}
          </ul>
        </details>}
      </div>}
    </fieldset>
    <div className="flex flex-wrap gap-2">
      <Button variant="outline" disabled={pending} onClick={download}>{copy.export}</Button>
      <Button variant="danger" disabled={disabled} onClick={() => {
        if (window.confirm(copy.confirm)) erase();
      }}>{copy.erase}</Button>
    </div>
  </div>;
}
