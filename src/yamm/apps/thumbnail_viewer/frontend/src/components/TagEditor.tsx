import { useMemo, useState, type FormEvent, type ReactNode } from "react";
import type { CatalogImage, Tag } from "../types";

interface Props {
  selected: CatalogImage[];
  tags: Tag[];
  busy: boolean;
  onAdd: (path: string) => void;
  onRemove: (tagId: number) => void;
  onClear: () => void;
  onSelectPage: () => void;
  /** Further actions for the selection (e.g. upscaling). */
  actions?: ReactNode;
}

/** Bottom bar for the current selection: add tags, remove YAMM assignments. */
export function TagEditor({ selected, tags, busy, onAdd, onRemove, onClear, onSelectPage, actions }: Props) {
  const [input, setInput] = useState("");
  const byPath = useMemo(() => new Map(tags.map((t) => [t.path, t])), [tags]);

  // tag path -> [images having it, images where it is a YAMM assignment]
  const usage = useMemo(() => {
    const map = new Map<string, [number, number]>();
    for (const img of selected) {
      for (const tag of img.tags) {
        const [n, u] = map.get(tag) ?? [0, 0];
        map.set(tag, [n + 1, u + (img.user_tags.includes(tag) ? 1 : 0)]);
      }
    }
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b, "de"));
  }, [selected]);

  const trimmed = input.trim();
  const exists = [...byPath.keys()].some((p) => p.toLocaleLowerCase("de") === trimmed.toLocaleLowerCase("de"));

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!trimmed || busy) return;
    onAdd(trimmed);
    setInput("");
  }

  return (
    <div className="sticky bottom-0 z-20 -mx-6 mt-4 border-t border-sky-900 bg-neutral-900/95 px-6 py-3 backdrop-blur">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="font-medium text-sky-200">{selected.length} ausgewählt</span>
        <button type="button" onClick={onSelectPage} className="text-xs text-sky-400 hover:text-sky-300">
          alle geladenen
        </button>
        <button type="button" onClick={onClear} className="text-xs text-neutral-400 hover:text-neutral-200">
          Auswahl aufheben
        </button>
        {actions}

        <form onSubmit={submit} className="ml-auto flex items-center gap-2">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            list="yamm-tag-paths"
            placeholder="Tag vergeben, z. B. Urlaub|2025"
            className="w-72 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1.5 outline-none focus:border-sky-500"
            aria-label="Tag hinzufügen"
          />
          <datalist id="yamm-tag-paths">
            {tags.map((t) => (
              <option key={t.id} value={t.path} />
            ))}
          </datalist>
          <button
            type="submit"
            disabled={!trimmed || busy}
            className="rounded-md bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500 disabled:bg-neutral-700 disabled:text-neutral-400"
          >
            {trimmed && !exists ? "Neu anlegen & vergeben" : "Vergeben"}
          </button>
        </form>
      </div>

      {usage.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5 text-xs">
          {usage.map(([path, [count, userCount]]) => {
            const tag = byPath.get(path);
            return (
              <span
                key={path}
                className={`flex items-center gap-1 rounded-full px-2 py-0.5 ${userCount ? "bg-emerald-800/70 text-emerald-50" : "bg-neutral-800 text-neutral-300"}`}
                title={userCount ? `${userCount}× in YAMM vergeben` : "aus Darktable (hier nicht entfernbar)"}
              >
                {path.replaceAll("|", " › ")}
                <span className="opacity-70">
                  {count}/{selected.length}
                </span>
                {userCount > 0 && tag ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onRemove(tag.id)}
                    className="ml-0.5 hover:text-white"
                    aria-label={`${path} von der Auswahl entfernen`}
                  >
                    ✕
                  </button>
                ) : (
                  <span aria-hidden>🔒</span>
                )}
              </span>
            );
          })}
        </div>
      )}
    </div>
  );
}
