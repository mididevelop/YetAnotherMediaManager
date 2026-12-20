import { formatCount } from "@yamm/ui";
import { useEffect, useMemo, useState } from "react";
import { catalogsApi } from "../api";
import type { CatalogInfo, TagPreview, TagTransferResult } from "../types";

interface Props {
  /** The catalog receiving the tags. */
  target: CatalogInfo;
  /** All catalogs (the source is chosen among the others). */
  catalogs: CatalogInfo[];
  initialSource?: string | null;
  /** Tags were copied (`result`) or the dialog was closed without copying (`null`). */
  onClose: (result: TagTransferResult | null) => void;
}

const isBelow = (path: string, parent: string) => path.startsWith(`${parent}|`);

/**
 * Copy tags from another catalog: the source's tag tree with checkboxes (all ticked).
 * Unticking a tag unticks its sub-tags; a sub-tag can be ticked again on its own, its
 * unticked parents are then created as plain levels. Tags the target has are greyed.
 */
export function TagTransferDialog({ target, catalogs, initialSource, onClose }: Props) {
  const sources = catalogs.filter((c) => c.database !== target.database);
  const [source, setSource] = useState(initialSource ?? sources[0]?.database ?? "");
  const [tags, setTags] = useState<TagPreview[] | null>(null);
  const [unticked, setUnticked] = useState<Set<string>>(new Set());
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!source) return;
    setTags(null);
    setUnticked(new Set());
    catalogsApi
      .tagPreview(target.database, source)
      .then(setTags)
      .catch((e: Error) => setError(e.message));
  }, [source, target.database]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose(null);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const fresh = useMemo(() => (tags ?? []).filter((t) => !t.exists), [tags]);
  const chosen = fresh.filter((t) => !unticked.has(t.path)).length;
  const needle = search.trim().toLocaleLowerCase("de");
  const shown = (tags ?? []).filter((t) => !needle || t.path.toLocaleLowerCase("de").includes(needle));

  function toggle(tag: TagPreview) {
    setUnticked((current) => {
      const next = new Set(current);
      const subtree = (tags ?? []).filter((t) => t.path === tag.path || isBelow(t.path, tag.path));
      if (current.has(tag.path)) next.delete(tag.path);
      else for (const t of subtree) next.add(t.path);
      return next;
    });
  }

  async function copy() {
    setBusy(true);
    setError(null);
    try {
      onClose(await catalogsApi.tagTransfer(target.database, source, [...unticked]));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  const sourceName = sources.find((c) => c.database === source)?.name ?? source;
  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-black/70 p-4"
      onClick={() => onClose(null)}
      role="dialog"
      aria-modal="true"
      aria-label="Tags übernehmen"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-3xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Tags übernehmen nach „{target.name}“</h2>
        <p className="text-neutral-400">
          Übernimmt nur den Tag-Baum, keine Bildzuordnungen. Vorhandene Tags bleiben unverändert. Abgewählte Tags
          werden ausgelassen; bleibt ein Unter-Tag angehakt, entsteht sein Eltern-Tag nur als Ebene.
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2">
            Von
            <select
              value={source}
              onChange={(e) => setSource(e.target.value)}
              className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1"
              aria-label="Quellkatalog"
            >
              {sources.map((c) => (
                <option key={c.database} value={c.database}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Tags suchen …"
            className="min-w-0 flex-1 rounded border border-neutral-700 bg-neutral-950 px-2 py-1"
          />
          <button type="button" onClick={() => setUnticked(new Set())} className="text-xs text-sky-300 hover:underline">
            Alle
          </button>
          <button
            type="button"
            onClick={() => setUnticked(new Set(fresh.map((t) => t.path)))}
            className="text-xs text-sky-300 hover:underline"
          >
            Keine
          </button>
        </div>
        {error && <p className="text-red-300">{error}</p>}
        <ul className="min-h-40 flex-1 overflow-y-auto rounded-lg border border-neutral-800 bg-neutral-950 p-2" aria-label="Tags der Quelle">
          {tags === null && !error && <li className="text-neutral-500">Lädt …</li>}
          {tags?.length === 0 && <li className="text-neutral-500">„{sourceName}“ hat keine Tags.</li>}
          {shown.map((tag) => (
            <li key={tag.path} style={{ paddingLeft: `${tag.depth * 1.25}rem` }}>
              <label className={`flex items-center gap-2 rounded px-1 py-0.5 ${tag.exists ? "text-neutral-500" : "hover:bg-neutral-800"}`}>
                <input
                  type="checkbox"
                  checked={tag.exists || !unticked.has(tag.path)}
                  disabled={tag.exists}
                  onChange={() => toggle(tag)}
                  aria-label={tag.path}
                />
                <span>{tag.name}</span>
                {tag.images > 0 && <span className="text-xs text-neutral-500">{formatCount(tag.images)} Bilder</span>}
                {tag.exists && <span className="text-xs">vorhanden</span>}
              </label>
            </li>
          ))}
        </ul>
        <div className="flex items-center justify-end gap-2">
          <span className="mr-auto text-neutral-400">
            {chosen} von {fresh.length} neuen Tags gewählt
          </span>
          <button type="button" onClick={() => onClose(null)} className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Abbrechen
          </button>
          <button
            type="button"
            onClick={() => void copy()}
            disabled={busy || !tags || chosen === 0}
            className="rounded-lg bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500 disabled:bg-neutral-800 disabled:text-neutral-500"
          >
            {busy ? "Übernimmt …" : `${chosen} Tags übernehmen`}
          </button>
        </div>
      </div>
    </div>
  );
}
