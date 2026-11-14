import { BOTTOM_BAR_VAR } from "@yamm/ui";
import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { catalogThumbnailUrl } from "../api";
import { loadValue, save } from "../storage";
import type { CatalogImage, Tag } from "../types";
import { TagSuggestionChips } from "./TagSuggestionChips";

interface Props {
  /** the selected images that are loaded (all of them, unless all filtered ones are selected) */
  selected: CatalogImage[];
  /** number of selected images (may exceed the loaded ones) */
  count: number;
  /** number of images matching the filter */
  total: number;
  tags: Tag[];
  busy: boolean;
  /** Give the selection these tags (one call for all of them). */
  onAdd: (paths: string[]) => void;
  onRemove: (tagId: number) => void;
  onClear: () => void;
  onSelectPage: () => void;
  onSelectAll: () => void;
  /** Metadata controls shown next to the selection count (rating, labels, …). */
  edit?: ReactNode;
  /** Frequent actions, right-aligned in the first row (compare, fields, delete, …). */
  actions?: ReactNode;
  /** Rarely used actions in a row folded out with "⋯ Mehr" (upscaling, export, …). */
  more?: ReactNode;
  /** Offer tags from similar images and the content (the search by content is available). */
  suggest?: boolean;
}

const MORE_KEY = "yamm.thumbnails.selectionMore";

/**
 * Bottom bar for the current selection: selection, `edit` and `actions` on top, the tag
 * input and the tags of the selection below, `more` folded out on demand. A single
 * selected image is shown with its thumbnail and name.
 */
export function TagEditor({
  selected,
  count,
  total,
  tags,
  busy,
  onAdd,
  onRemove,
  onClear,
  onSelectPage,
  onSelectAll,
  edit,
  actions,
  more,
  suggest = false,
}: Props) {
  const [input, setInput] = useState("");
  const [showMore, setShowMore] = useState(() => loadValue(MORE_KEY, false));
  const bar = useRef<HTMLDivElement>(null);

  // tell the layout how high this bar is, so its floating buttons stay above it
  useEffect(() => {
    const element = bar.current;
    if (!element) return;
    const root = document.documentElement.style;
    const observer = new ResizeObserver(() => root.setProperty(BOTTOM_BAR_VAR, `${element.offsetHeight}px`));
    observer.observe(element);
    return () => {
      observer.disconnect();
      root.removeProperty(BOTTOM_BAR_VAR);
    };
  }, []);
  const single = count === 1 && selected.length === 1 ? selected[0] : null;
  // with all filtered images selected, the tags shown are those of the loaded ones
  const partial = count > selected.length;
  const selectAll =
    total > count ? (
      <button type="button" onClick={onSelectAll} className="text-xs text-sky-400 hover:text-sky-300">
        alle {total.toLocaleString("de-DE")} gefilterten
      </button>
    ) : null;

  function toggleMore() {
    setShowMore(!showMore);
    save(MORE_KEY, !showMore);
  }
  const byPath = useMemo(() => new Map(tags.map((t) => [t.path, t])), [tags]);

  // tag path -> number of selected images having it
  const usage = useMemo(() => {
    const map = new Map<string, number>();
    for (const img of selected) {
      for (const tag of img.tags) map.set(tag, (map.get(tag) ?? 0) + 1);
    }
    return [...map.entries()].sort(([a], [b]) => a.localeCompare(b, "de"));
  }, [selected]);

  const trimmed = input.trim();
  const wanted = trimmed.toLocaleLowerCase("de");
  const exists = [...byPath.keys()].some((p) => p.toLocaleLowerCase("de") === wanted);
  // a single-level synonym gives the tag it belongs to (the server resolves it)
  const synonymOf =
    !exists && wanted && !wanted.includes("|")
      ? tags.find((t) => t.synonyms.some((w) => w.toLocaleLowerCase("de") === wanted))
      : undefined;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!trimmed || busy) return;
    onAdd([trimmed]);
    setInput("");
  }

  return (
    <div
      ref={bar}
      className="sticky bottom-0 z-20 -mx-3 mt-4 space-y-2 border-t border-sky-900 bg-neutral-900/95 px-3 py-3 sm:-mx-6 sm:px-6 text-sm backdrop-blur"
      role="region"
      aria-label="Auswahl"
    >
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <div className="flex min-w-0 items-center gap-3">
          {single ? (
            <>
              <img
                src={catalogThumbnailUrl(single.id, 256, single.filename)}
                alt=""
                className="size-10 shrink-0 rounded object-cover"
              />
              <span className="min-w-0">
                <span className="block max-w-56 truncate font-medium text-sky-200" title={single.path}>
                  {single.filename}
                </span>
                <span className="flex gap-3 text-xs">
                  <button type="button" onClick={onSelectPage} className="text-sky-400 hover:text-sky-300">
                    alle geladenen
                  </button>
                  {selectAll}
                  <button type="button" onClick={onClear} aria-label="Auswahl aufheben" className="text-neutral-400 hover:text-neutral-200">
                    aufheben
                  </button>
                </span>
              </span>
            </>
          ) : (
            <>
              <span className="font-medium text-sky-200">{count.toLocaleString("de-DE")} ausgewählt</span>
              <button type="button" onClick={onSelectPage} className="text-xs text-sky-400 hover:text-sky-300">
                alle geladenen
              </button>
              {selectAll}
              <button type="button" onClick={onClear} aria-label="Auswahl aufheben" className="text-xs text-neutral-400 hover:text-neutral-200">
                aufheben
              </button>
            </>
          )}
        </div>
        {edit}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {actions}
          {more && (
            <button
              type="button"
              onClick={toggleMore}
              aria-expanded={showMore}
              className={`rounded-md border px-2.5 py-1 text-xs ${showMore ? "border-sky-600 text-sky-100" : "border-neutral-700 text-neutral-300"} hover:bg-neutral-800`}
              title="Beschreiben, Hochskalieren, Export, Metadaten kopieren/einfügen, aus dem Katalog entfernen"
            >
              ⋯ Mehr {showMore ? "▴" : "▾"}
            </button>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <form onSubmit={submit} className="flex items-center gap-2">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            list="yamm-tag-paths"
            placeholder="Tag vergeben, z. B. Urlaub|2025"
            className="w-72 max-w-[55vw] rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 outline-none focus:border-sky-500"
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
            className="whitespace-nowrap rounded-md bg-sky-600 px-3 py-1 font-medium text-white hover:bg-sky-500 disabled:bg-neutral-700 disabled:text-neutral-400"
          >
            {synonymOf
              ? `„${synonymOf.path.replaceAll("|", " › ")}“ vergeben`
              : trimmed && !exists
                ? "Neu anlegen & vergeben"
                : "Vergeben"}
          </button>
        </form>
        {partial && usage.length > 0 && (
          <span className="text-xs text-neutral-500" title="Vergeben und Entfernen gelten für alle ausgewählten Bilder">
            Tags der {selected.length.toLocaleString("de-DE")} geladenen:
          </span>
        )}
        {usage.map(([path, used]) => {
          const tag = byPath.get(path);
          return (
            <span
              key={path}
              className="flex items-center gap-1 rounded-full bg-neutral-800 px-2 py-0.5 text-xs text-neutral-200"
              title={
                partial
                  ? `${used} von ${selected.length} geladenen Bildern; ✕ entfernt den Tag von allen ${count} ausgewählten`
                  : `${used} von ${selected.length} ausgewählten Bildern`
              }
            >
              {path.replaceAll("|", " › ")}
              <span className="opacity-70">
                {used}/{selected.length}
              </span>
              {tag && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onRemove(tag.id)}
                  className="ml-0.5 hover:text-white"
                  aria-label={`${path} von der Auswahl entfernen`}
                >
                  ✕
                </button>
              )}
            </span>
          );
        })}
        {suggest && selected.length > 0 && <TagSuggestionChips selected={selected} busy={busy} onAdd={onAdd} />}
      </div>

      {more && showMore && (
        <div className="flex flex-wrap items-center gap-2 border-t border-neutral-800 pt-2">{more}</div>
      )}
    </div>
  );
}
