import { useEffect, useState } from "react";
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
  onAdd: (path: string) => void;
}

/** Whether `image` has the tag `path` or one of its sub-tags. */
const hasTag = (image: CatalogImage, path: string) =>
  image.tags.some((t) => t === path || t.startsWith(`${path}|`));

function why(s: TagSuggestion): string {
  const parts = [];
  if (s.similar !== null) parts.push(`${Math.round(s.similar * 100)} % der ähnlichen getaggten Bilder haben diesen Tag`);
  if (s.content !== null) parts.push("der Bildinhalt passt zum Tag-Namen (SigLIP)");
  if (s.vlm) parts.push("das Bildmodell hat den Tag gewählt");
  return `${parts.join("; ")} – klicken zum Vergeben`;
}

/**
 * Tags worth adding to the selection, from similar tagged images and the image content
 * (search by content); a click adds one. Tags all selected images have are left out.
 */
export function TagSuggestionChips({ selected, busy, onAdd }: Props) {
  const ids = selected.slice(0, MAX_SOURCES).map((img) => img.id);
  const key = ids.join(",");
  const [result, setResult] = useState<{ key: string; data: TagSuggestions } | null>(null);
  const [failed, setFailed] = useState<{ key: string; message: string } | null>(null);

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
  return (
    <span className="flex flex-wrap items-center gap-1.5" aria-label="Tag-Vorschläge">
      <span className="text-xs text-violet-300/80">Vorschläge:</span>
      {open.map((s) => (
        <button
          key={s.id}
          type="button"
          disabled={busy}
          onClick={() => onAdd(s.path)}
          title={why(s)}
          className="rounded-full border border-dashed border-violet-700 px-2 py-0.5 text-xs text-violet-100 hover:bg-violet-900/50 disabled:opacity-50"
        >
          + {s.path.replaceAll("|", " › ")}
          {s.content !== null && <span className="ml-1 opacity-60">◈</span>}
          {s.vlm && <span className="ml-1 opacity-60">◆</span>}
        </button>
      ))}
    </span>
  );
}
