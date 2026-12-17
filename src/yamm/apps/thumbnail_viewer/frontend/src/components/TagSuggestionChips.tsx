import { useEffect, useState, type MouseEvent } from "react";
import { searchApi } from "../api";
import type { CatalogImage, TagSuggestion, TagSuggestions } from "../types";

/** Images the server bases its suggestions on (the first ones of a bigger selection). */
const MAX_SOURCES = 20;
/** Wait this long after a selection change (clicking through images stays quick). */
const DELAY_MS = 400;

interface Props {
  /** the selected images that are loaded */
  selected: CatalogImage[];
  busy: boolean;
  /** Give the selection these tags. */
  onAdd: (paths: string[]) => void;
}

/** Whether `image` has the tag `path` or one of its sub-tags. */
const hasTag = (image: CatalogImage, path: string) =>
  image.tags.some((t) => t === path || t.startsWith(`${path}|`));

function why(s: TagSuggestion): string {
  const parts = [];
  if (s.similar !== null) parts.push(`${Math.round(s.similar * 100)} % der ähnlichen getaggten Bilder haben diesen Tag`);
  if (s.content !== null) parts.push("der Bildinhalt passt zum Tag-Namen (SigLIP)");
  if (s.vlm) parts.push("das Bildmodell hat den Tag gewählt");
  if (s.file) parts.push(`der Dateiname enthält „${s.file}“`);
  if (s.prompt) parts.push(`der Prompt enthält „${s.prompt}“`);
  return `${parts.join("; ")} – klicken zum Vergeben, Strg/Umschalt+Klick zum Markieren mehrerer`;
}

/**
 * Tags worth adding to the selection, from similar tagged images and the image content
 * (search by content); a click adds one. Strg/Shift+click marks several (once one is
 * marked, a plain click marks too), "vergeben" adds the marked ones in one go. Tags all
 * selected images have are left out.
 */
export function TagSuggestionChips({ selected, busy, onAdd }: Props) {
  const ids = selected.slice(0, MAX_SOURCES).map((img) => img.id);
  const key = ids.join(",");
  const [result, setResult] = useState<{ key: string; data: TagSuggestions } | null>(null);
  const [failed, setFailed] = useState<{ key: string; message: string } | null>(null);
  // marked suggestions belong to the selection they were marked for
  const [marks, setMarks] = useState<{ key: string; paths: string[] }>({ key: "", paths: [] });
  const marked = marks.key === key ? marks.paths : [];

  useEffect(() => {
    if (!key) return;
    let current = true;
    const timer = setTimeout(() => {
      searchApi
        .tagSuggestions(key.split(",").map(Number))
        .then((data) => current && setResult({ key, data }))
        .catch((e: Error) => current && setFailed({ key, message: e.message }));
    }, DELAY_MS);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [key]);

  if (failed?.key === key) return <span className="text-xs text-red-300">Tag-Vorschläge: {failed.message}</span>;
  if (!result || result.key !== key) {
    return <span className="text-xs text-neutral-600">Tag-Vorschläge …</span>;
  }
  const { data } = result;
  if (data.analysed === 0 && data.suggestions.length === 0) {
    return (
      <span className="text-xs text-neutral-600" title="Erst für die Inhaltssuche analysieren (Inhaltssuche im Filter)">
        keine Tag-Vorschläge: nicht analysiert
      </span>
    );
  }
  const open = data.suggestions.filter((s) => !selected.every((img) => hasTag(img, s.path)));
  if (open.length === 0) return <span className="text-xs text-neutral-600">keine Tag-Vorschläge</span>;
  const shown = marked.filter((path) => open.some((s) => s.path === path));
  const mark = (paths: string[]) => setMarks({ key, paths });
  const toggle = (path: string) =>
    mark(shown.includes(path) ? shown.filter((p) => p !== path) : [...shown, path]);
  function click(event: MouseEvent, path: string) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || shown.length > 0) toggle(path);
    else onAdd([path]);
  }
  function addMarked() {
    onAdd(shown);
    mark([]);
  }
  return (
    <span className="flex flex-wrap items-center gap-1.5" aria-label="Tag-Vorschläge">
      <span className="text-xs text-violet-300/80">Vorschläge:</span>
      {open.map((s) => (
        <button
          key={s.id}
          type="button"
          disabled={busy}
          onClick={(e) => click(e, s.path)}
          title={why(s)}
          aria-pressed={shown.includes(s.path)}
          className={`rounded-full border px-2 py-0.5 text-xs text-violet-100 hover:bg-violet-900/50 disabled:opacity-50 ${
            shown.includes(s.path) ? "border-violet-400 bg-violet-800/60" : "border-dashed border-violet-700"
          }`}
        >
          {shown.includes(s.path) ? "✓" : "+"} {s.path.replaceAll("|", " › ")}
          {s.content !== null && <span className="ml-1 opacity-60">◈</span>}
          {s.vlm && <span className="ml-1 opacity-60">◆</span>}
          {s.file && <span className="ml-1 opacity-60">#</span>}
          {s.prompt && <span className="ml-1 opacity-60">❝</span>}
        </button>
      ))}
      {shown.length > 0 ? (
        <>
          <button
            type="button"
            disabled={busy}
            onClick={addMarked}
            className="rounded-full bg-violet-700 px-2 py-0.5 text-xs text-white hover:bg-violet-600 disabled:opacity-50"
          >
            {shown.length} vergeben
          </button>
          <button
            type="button"
            onClick={() => mark([])}
            className="text-xs text-neutral-400 hover:text-neutral-200"
            title="Markierung aufheben"
          >
            ✕
          </button>
        </>
      ) : (
        open.length > 1 && (
          <button
            type="button"
            onClick={() => mark(open.map((s) => s.path))}
            className="text-xs text-violet-300/80 hover:text-violet-200"
            title="Alle Vorschläge markieren (danach einzelne abwählen)"
          >
            alle markieren
          </button>
        )
      )}
    </span>
  );
}
