import { HttpError } from "@yamm/ui";
import { useCallback, useEffect, useState } from "react";
import { collectionsApi } from "../api";
import { describe, filterKey, isUnfiltered, savable } from "../filters";
import type { Collection, Filters } from "../types";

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

  function saveCurrent() {
    const name = window.prompt(`Aktuellen Filter speichern als:\n${describe(filters)}`)?.trim();
    if (!name) return;
    void run(async () => {
      try {
        await collectionsApi.save(name, savable(filters));
      } catch (e) {
        if (!(e instanceof HttpError && e.status === 409)) throw e;
        if (window.confirm(`Die Sammlung „${name}“ gibt es schon. Ersetzen?`)) {
          await collectionsApi.save(name, savable(filters), true);
        }
      }
    });
  }

  function rename(collection: Collection) {
    const name = window.prompt("Neuer Name:", collection.name)?.trim();
    if (name && name !== collection.name) void run(() => collectionsApi.update(collection.id, { name }));
  }

  function remove(collection: Collection) {
    if (window.confirm(`Sammlung „${collection.name}“ löschen? Die Bilder bleiben unverändert.`)) {
      void run(() => collectionsApi.remove(collection.id));
    }
  }

  const savedKeys = new Set(collections.map((c) => filterKey(c.filter)));
  const recentOnly = recent.filter((f) => !savedKeys.has(filterKey(f)));

  return (
    <section className="max-h-[35%] shrink-0 overflow-y-auto border-b border-neutral-800 p-2" aria-label="Sammlungen">
      <div className="flex items-center px-1 pb-1">
        <h3 className="text-xs font-semibold tracking-wider text-neutral-500 uppercase">Sammlungen</h3>
        <button
          type="button"
          onClick={saveCurrent}
          disabled={isUnfiltered(filters) && filters.order === "taken_desc"}
          className="ml-auto rounded px-1.5 text-xs text-sky-400 hover:text-sky-300 disabled:text-neutral-600"
          title="Den aktuellen Filter unter einem Namen speichern"
        >
          + Filter speichern
        </button>
      </div>
      {error && <p className="m-1 rounded bg-red-950/60 p-1.5 text-xs text-red-200">{error}</p>}
      {collections.length === 0 && (
        <p className="px-2 pb-1 text-xs text-neutral-600">Noch keine – Filter setzen und speichern.</p>
      )}
      <ul className="text-sm">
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
                onClick={() => rename(c)}
                className="px-1 text-xs text-neutral-500 hover:text-neutral-200"
                aria-label={`${c.name} umbenennen`}
              >
                ✎
              </button>
              <button
                type="button"
                onClick={() => remove(c)}
                className="px-1 text-xs text-neutral-500 hover:text-red-300"
                aria-label={`${c.name} löschen`}
              >
                🗑
              </button>
            </span>
          </li>
        ))}
      </ul>
      {recentOnly.length > 0 && (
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
