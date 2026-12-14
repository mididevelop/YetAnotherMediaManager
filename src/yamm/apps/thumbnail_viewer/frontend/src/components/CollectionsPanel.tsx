import { HttpError } from "@yamm/ui";
import { useCallback, useEffect, useState } from "react";
import { collectionsApi } from "../api";
import { describe, filterKey, isUnfiltered, savable } from "../filters";
import { collectionSource, useSlideshow } from "../slideshow/useSlideshow";
import type { Collection, Filters } from "../types";
import { confirmDialog, promptDialog } from "./Dialogs";
import { FoldHeading, useFolded } from "./Fold";

interface Props {
  filters: Filters;
  /** Recently used filters, newest first (kept per browser). */
  recent: Partial<Filters>[];
  onApply: (filters: Partial<Filters>) => void;
}

const itemClass = (active: boolean) =>
  `flex w-full min-w-0 items-center gap-2 rounded-md px-2 py-1 text-left ${active ? "bg-sky-600/25 text-white" : "text-neutral-300 hover:bg-neutral-800"}`;

/** Saved filters ("Sammlungen") and the recently used ones, like Darktable's collections. */
export function CollectionsPanel({ filters, recent, onApply }: Props) {
  const [collections, setCollections] = useState<Collection[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [folded, toggleFolded] = useFolded("collections");
  const slideshow = useSlideshow();
  const current = filterKey(savable(filters));

  const reload = useCallback(() => {
    collectionsApi
      .list()
      .then(setCollections)
      .catch((e: Error) => setError(e.message));
  }, []);
  useEffect(reload, [reload]);

  async function run(action: () => Promise<unknown>) {
    setError(null);
    try {
      await action();
      reload();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function saveCurrent() {
    const name = await promptDialog(`Aktuellen Filter speichern als:\n${describe(filters)}`, {
      title: "Sammlung speichern",
      confirmLabel: "Speichern",
    });
    if (!name) return;
    void run(async () => {
      try {
        await collectionsApi.save(name, savable(filters));
      } catch (e) {
        if (!(e instanceof HttpError && e.status === 409)) throw e;
        if (await confirmDialog(`Die Sammlung „${name}“ gibt es schon. Ersetzen?`, { confirmLabel: "Ersetzen" })) {
          await collectionsApi.save(name, savable(filters), true);
        }
      }
    });
  }

  async function rename(collection: Collection) {
    const name = await promptDialog("Neuer Name:", {
      title: "Sammlung umbenennen",
      defaultValue: collection.name,
      confirmLabel: "Umbenennen",
    });
    if (name && name !== collection.name) void run(() => collectionsApi.update(collection.id, { name }));
  }

  async function remove(collection: Collection) {
    const question = `Sammlung „${collection.name}“ löschen? Die Bilder bleiben unverändert.`;
    if (await confirmDialog(question, { title: "Sammlung löschen", confirmLabel: "Löschen", danger: true })) {
      void run(() => collectionsApi.remove(collection.id));
    }
  }

  const savedKeys = new Set(collections.map((c) => filterKey(c.filter)));
  const recentOnly = recent.filter((f) => !savedKeys.has(filterKey(f)));

  return (
    <section className="max-h-[35%] shrink-0 overflow-y-auto border-b border-neutral-800 p-2" aria-label="Sammlungen">
      <div className="flex items-center px-1 pb-1">
        <FoldHeading folded={folded} onToggle={toggleFolded}>
          Sammlungen
        </FoldHeading>
        <button
          type="button"
          onClick={() => void saveCurrent()}
          disabled={isUnfiltered(filters) && filters.order === "taken_desc"}
          className="ml-auto rounded px-1.5 text-xs text-sky-400 hover:text-sky-300 disabled:text-neutral-600"
          title="Den aktuellen Filter unter einem Namen speichern"
        >
          + Filter speichern
        </button>
      </div>
      {error && <p className="m-1 rounded bg-red-950/60 p-1.5 text-xs text-red-200">{error}</p>}
      {!folded && collections.length === 0 && (
        <p className="px-2 pb-1 text-xs text-neutral-600">Noch keine – Filter setzen und speichern.</p>
      )}
      <ul className="text-sm" hidden={folded}>
        {collections.map((c) => (
          <li key={c.id} className="group flex items-center">
            <button
              type="button"
              onClick={() => onApply(c.filter)}
              title={describe(c.filter)}
              className={itemClass(filterKey(c.filter) === current)}
            >
              <span className="truncate">{c.name}</span>
            </button>
            <span className="flex shrink-0 opacity-0 group-hover:opacity-100 focus-within:opacity-100">
              <button
                type="button"
                disabled={!slideshow.ready}
                onClick={(e) =>
                  slideshow.start(collectionSource(c), { dialog: e.shiftKey, onCollectionChanged: reload })
                }
                className="px-1 text-xs text-neutral-500 hover:text-sky-300"
                aria-label={`${c.name} als Diashow`}
                title={`„${c.name}“ als Diashow zeigen${c.slideshow ? " (mit eigenen Einstellungen)" : ""} · Shift+Klick: Einstellungen · Adresse: #slideshow?collection=${c.id}`}
              >
                ▶
              </button>
              {slideshow.makeVideo && (
                <button
                  type="button"
                  disabled={!slideshow.ready}
                  onClick={() => slideshow.makeVideo?.(collectionSource(c))}
                  className="px-1 text-xs text-neutral-500 hover:text-sky-300"
                  aria-label={`Video aus „${c.name}“`}
                  title={`Aus „${c.name}“ eine Diashow als Video (MP4) machen`}
                >
                  🎞
                </button>
              )}
              <button
                type="button"
                onClick={() => void rename(c)}
                className="px-1 text-xs text-neutral-500 hover:text-neutral-200"
                aria-label={`${c.name} umbenennen`}
              >
                ✎
              </button>
              <button
                type="button"
                onClick={() => void remove(c)}
                className="px-1 text-xs text-neutral-500 hover:text-red-300"
                aria-label={`${c.name} löschen`}
              >
                🗑
              </button>
            </span>
          </li>
        ))}
      </ul>
      {!folded && recentOnly.length > 0 && (
        <details className="mt-1 text-sm">
          <summary className="cursor-pointer px-1 text-xs text-neutral-500 hover:text-neutral-300">
            Zuletzt verwendet ({recentOnly.length})
          </summary>
          <ul aria-label="Zuletzt verwendet">
            {recentOnly.map((f) => {
              const label = describe(f);
              return (
                <li key={filterKey(f)}>
                  <button
                    type="button"
                    onClick={() => onApply(f)}
                    title={label}
                    className={itemClass(filterKey(f) === current)}
                  >
                    <span className="truncate text-xs">{label}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </details>
      )}
    </section>
  );
}
