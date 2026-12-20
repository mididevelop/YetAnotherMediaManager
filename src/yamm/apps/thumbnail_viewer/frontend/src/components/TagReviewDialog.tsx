import { formatCount } from "@yamm/ui";
import { useEffect, useMemo, useRef, useState } from "react";
import { catalogApi, catalogThumbnailUrl, PER_IMAGE_CHUNK, searchApi } from "../api";
import type { TaggingResult, TagSuggestion } from "../types";

interface Props {
  /** the selected images (all of them, loaded or not) */
  ids: number[];
  /** Tags were given (`result`, `summary`) or the dialog was closed without (`null`). */
  onClose: (done: { result: TaggingResult; summary: string } | null) => void;
}

/** One image a tag is suggested for, and why. */
interface Entry {
  imageId: number;
  similar: number | null;
  content: number | null;
  vlm: boolean;
  prompt: string | null;
  file: string | null;
}

/** A suggested tag with the images it is suggested for (most certain first). */
interface Group {
  id: number;
  path: string;
  entries: Entry[];
}

const label = (path: string) => path.replaceAll("|", " › ");
const key = (tagId: number, imageId: number) => `${tagId}:${imageId}`;

function why(entry: Entry): string {
  const parts = [];
  if (entry.similar !== null) parts.push(`${Math.round(entry.similar * 100)} % der ähnlichen getaggten Bilder haben den Tag`);
  if (entry.content !== null) parts.push("der Bildinhalt passt zum Tag-Namen");
  if (entry.vlm) parts.push("das Bildmodell hat den Tag gewählt");
  if (entry.file) parts.push(`der Dateiname enthält „${entry.file}“`);
  if (entry.prompt) parts.push(`der Prompt enthält „${entry.prompt}“`);
  return parts.join("; ");
}

/** Group the suggestions per image by tag: most images first. */
function groupByTag(images: Record<string, TagSuggestion[]>): Group[] {
  const groups = new Map<number, Group>();
  for (const [imageId, suggestions] of Object.entries(images)) {
    for (const s of suggestions) {
      const group = groups.get(s.id) ?? { id: s.id, path: s.path, entries: [] };
      group.entries.push({
        imageId: Number(imageId),
        similar: s.similar,
        content: s.content,
        vlm: s.vlm,
        prompt: s.prompt,
        file: s.file ?? null,
      });
      groups.set(s.id, group);
    }
  }
  for (const group of groups.values()) {
    group.entries.sort((a, b) => (b.similar ?? 0) - (a.similar ?? 0) || (b.content ?? 0) - (a.content ?? 0));
  }
  return [...groups.values()].sort((a, b) => b.entries.length - a.entries.length || a.path.localeCompare(b.path, "de"));
}

/**
 * Tag many images at once: suggestions for each selected image on its own (similar tagged
 * images, image content), grouped by tag. Ticked tags go to their images; single images
 * can be left out in the folded-out list.
 */
export function TagReviewDialog({ ids, onClose }: Props) {
  const [loaded, setLoaded] = useState(0);
  const [images, setImages] = useState<Record<string, TagSuggestion[]> | null>(null);
  const [content, setContent] = useState(false);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [left, setLeft] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [search, setSearch] = useState("");
  const [applying, setApplying] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const closed = useRef(false);

  // the suggestions in chunks, one after another (the dialog shows how far it got)
  useEffect(() => {
    closed.current = false;
    (async () => {
      const found: Record<string, TagSuggestion[]> = {};
      let compared = false;
      for (let start = 0; start < ids.length; start += PER_IMAGE_CHUNK) {
        const chunk = await searchApi.tagSuggestionsPerImage(ids.slice(start, start + PER_IMAGE_CHUNK));
        if (closed.current) return;
        Object.assign(found, chunk.images);
        compared ||= chunk.content;
        setLoaded(Math.min(start + PER_IMAGE_CHUNK, ids.length));
      }
      setImages(found);
      setContent(compared);
    })().catch((e: Error) => !closed.current && setError(e.message));
    return () => {
      closed.current = true;
    };
  }, [ids]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && applying === null) onClose(null);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, applying]);

  const groups = useMemo(() => (images ? groupByTag(images) : []), [images]);
  const needle = search.trim().toLocaleLowerCase("de");
  const shown = groups.filter((g) => !needle || g.path.toLocaleLowerCase("de").includes(needle));
  const picked = (group: Group) => group.entries.filter((e) => !left.has(key(group.id, e.imageId)));
  const plan = groups.filter((g) => chosen.has(g.id)).map((g) => ({ group: g, ids: picked(g).map((e) => e.imageId) }));
  const work = plan.filter((p) => p.ids.length > 0);
  const assignments = work.reduce((sum, p) => sum + p.ids.length, 0);
  const analysed = images ? Object.keys(images).length : 0;

  function toggleSet<T>(set: Set<T>, value: T): Set<T> {
    const next = new Set(set);
    if (next.has(value)) next.delete(value);
    else next.add(value);
    return next;
  }

  async function apply() {
    setApplying(0);
    setError(null);
    const result: TaggingResult = { images: {}, tags: [] };
    try {
      for (const [i, { group, ids: imageIds }] of work.entries()) {
        setApplying(i);
        const next = await catalogApi.tagging(imageIds, [group.path]);
        // later answers carry the newer tags of an image and the current tag tree
        Object.assign(result.images, next.images);
        result.tags = next.tags;
      }
      if (work.length) {
        const tagWord = work.length === 1 ? `Tag „${label(work[0].group.path)}“` : `${work.length} Tags`;
        onClose({ result, summary: `${tagWord} vergeben (${formatCount(assignments)} Zuweisung${assignments === 1 ? "" : "en"}).` });
      }
    } catch (e) {
      setError((e as Error).message);
      setApplying(null);
    }
  }

  const loading = images === null;
  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-black/70 p-4"
      onClick={() => applying === null && onClose(null)}
      role="dialog"
      aria-modal="true"
      aria-label="Tags vorschlagen"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-4xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Tags vorschlagen für {formatCount(ids.length)} Bilder</h2>
        <p className="text-neutral-400">
          Für jedes Bild einzeln: Tags ähnlicher getaggter Bilder
          {content ? " und Tags, deren Name zum Bildinhalt passt (◈)" : ""}. Angehakte Tags werden den aufgeführten Bildern
          gegeben; unter „Bilder“ lassen sich einzelne Bilder abwählen.
        </p>
        {loading && !error && (
          <div className="flex flex-col gap-1.5" role="status">
            <span className="text-neutral-300">
              Prüft {formatCount(loaded)} / {formatCount(ids.length)} Bilder …
            </span>
            <div className="h-1.5 overflow-hidden rounded-full bg-neutral-800" role="progressbar" aria-label="Fortschritt der Vorschläge">
              <div className="h-full bg-violet-500 transition-[width]" style={{ width: `${(100 * loaded) / ids.length}%` }} />
            </div>
          </div>
        )}
        {!loading && (
          <div className="flex flex-wrap items-center gap-3">
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Tags suchen …"
              aria-label="Tags suchen"
              className="min-w-0 flex-1 rounded border border-neutral-700 bg-neutral-950 px-2 py-1"
            />
            <button type="button" onClick={() => setChosen(new Set(shown.map((g) => g.id)))} className="text-xs text-sky-300 hover:underline">
              Alle
            </button>
            <button type="button" onClick={() => setChosen(new Set())} className="text-xs text-sky-300 hover:underline">
              Keine
            </button>
          </div>
        )}
        {!loading && analysed < ids.length && (
          <p className="text-amber-300">
            {formatCount(ids.length - analysed)} der Bilder sind noch nicht für die Inhaltssuche analysiert und bekommen keine
            Vorschläge.
          </p>
        )}
        {error && <p className="text-red-300">{error}</p>}
        {!loading && (
          <ul className="min-h-40 flex-1 overflow-y-auto rounded-lg border border-neutral-800 bg-neutral-950 p-2" aria-label="Vorgeschlagene Tags">
            {groups.length === 0 && <li className="text-neutral-500">Keine Vorschläge für diese Bilder.</li>}
            {shown.map((group) => {
              const count = picked(group).length;
              const similar = group.entries.filter((e) => e.similar !== null);
              const share = similar.length
                ? Math.round((100 * similar.reduce((sum, e) => sum + (e.similar ?? 0), 0)) / similar.length)
                : null;
              const byContent = group.entries.filter((e) => e.content !== null).length;
              const expanded = open.has(group.id);
              return (
                <li key={group.id} className="rounded px-1 py-0.5 hover:bg-neutral-900">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <label className="flex min-w-0 items-center gap-2">
                      <input
                        type="checkbox"
                        checked={chosen.has(group.id)}
                        onChange={() => setChosen((c) => toggleSet(c, group.id))}
                        aria-label={group.path}
                      />
                      <span className="truncate text-violet-100">{label(group.path)}</span>
                    </label>
                    <span className="text-xs text-neutral-400">
                      {count === group.entries.length ? formatCount(count) : `${formatCount(count)} von ${formatCount(group.entries.length)}`} Bild
                      {group.entries.length === 1 ? "" : "er"}
                    </span>
                    {share !== null && (
                      <span className="text-xs text-neutral-500" title="Mittlerer Anteil der ähnlichen getaggten Bilder mit diesem Tag">
                        Ø {share} % ähnliche
                      </span>
                    )}
                    {byContent > 0 && (
                      <span className="text-xs text-violet-300/70" title="Bilder, deren Inhalt zum Tag-Namen passt">
                        ◈ {formatCount(byContent)}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => setOpen((o) => toggleSet(o, group.id))}
                      aria-expanded={expanded}
                      className="ml-auto text-xs text-sky-300 hover:underline"
                    >
                      Bilder {expanded ? "▴" : "▾"}
                    </button>
                  </div>
                  {expanded && (
                    <div className="mt-1.5 mb-1 flex flex-wrap gap-1.5 pl-6" aria-label={`Bilder für ${group.path}`}>
                      {group.entries.map((entry) => {
                        const k = key(group.id, entry.imageId);
                        const out = left.has(k);
                        return (
                          <button
                            key={entry.imageId}
                            type="button"
                            onClick={() => setLeft((l) => toggleSet(l, k))}
                            title={`${why(entry)} – klicken zum ${out ? "Aufnehmen" : "Weglassen"}`}
                            aria-pressed={!out}
                            className={`relative size-16 overflow-hidden rounded border-2 ${out ? "border-transparent opacity-30" : "border-violet-500"}`}
                          >
                            <img src={catalogThumbnailUrl(entry.imageId, 256)} alt="" loading="lazy" className="size-full object-cover" />
                            {entry.content !== null && (
                              <span className="absolute right-0.5 bottom-0 text-xs text-violet-200 drop-shadow">◈</span>
                            )}
                            {entry.file && (
                              <span className="absolute top-0 left-0.5 text-xs text-violet-200 drop-shadow">#</span>
                            )}
                            {entry.prompt && (
                              <span className="absolute bottom-0 left-0.5 text-xs text-violet-200 drop-shadow">❝</span>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        <div className="flex items-center justify-end gap-2">
          <span className="mr-auto text-neutral-400">
            {applying !== null
              ? `Vergibt Tag ${applying + 1} von ${work.length} …`
              : `${work.length} Tags gewählt · ${formatCount(assignments)} Zuweisungen`}
          </span>
          <button
            type="button"
            onClick={() => onClose(null)}
            disabled={applying !== null}
            className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800 disabled:opacity-50"
          >
            Abbrechen
          </button>
          <button
            type="button"
            onClick={() => void apply()}
            disabled={applying !== null || assignments === 0}
            className="rounded-lg bg-violet-600 px-3 py-1.5 font-medium text-white hover:bg-violet-500 disabled:bg-neutral-800 disabled:text-neutral-500"
          >
            {applying !== null ? "Vergibt …" : "Tags vergeben"}
          </button>
        </div>
      </div>
    </div>
  );
}
