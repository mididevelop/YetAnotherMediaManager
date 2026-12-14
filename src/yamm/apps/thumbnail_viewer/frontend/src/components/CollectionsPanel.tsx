import { HttpError } from "@yamm/ui";
import { useState } from "react";
import { collectionsApi } from "../api";
import { describe, filterKey, isUnfiltered, savable } from "../filters";
import type { Collections } from "../hooks/useCollections";
import { collectionSource, useSlideshow } from "../slideshow/useSlideshow";
import type { Collection, Filters } from "../types";
import { confirmDialog, promptDialog } from "./Dialogs";
import { FoldHeading, useFolded } from "./Fold";

interface Props {
  filters: Filters;
  /** Recently used filters, newest first (kept per browser). */
  recent: Partial<Filters>[];
  collections: Collections;
  onApply: (filters: Partial<Filters>) => void;
  onOpenAlbum: (album: { id: number; name: string }) => void;
  onCloseAlbum: () => void;
}

const itemClass = (active: boolean) =>
  `flex w-full min-w-0 items-center gap-2 rounded-md px-2 py-1 text-left ${active ? "bg-sky-600/25 text-white" : "text-neutral-300 hover:bg-neutral-800"}`;

const kindName = (collection: Collection) => (collection.kind === "album" ? "Album" : "Sammlung");

/** Saved filters and albums ("Sammlungen") and the recently used filters, like Darktable's collections. */
export function CollectionsPanel({ filters, recent, collections: stored, onApply, onOpenAlbum, onCloseAlbum }: Props) {
  const collections = stored.list ?? [];
  const { reload } = stored;
  const [error, setError] = useState<string | null>(null);
  const [folded, toggleFolded] = useFolded("collections");
  const slideshow = useSlideshow();
  const current = filterKey(savable(filters));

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

  async function createAlbum() {
    const name = await promptDialog("Name des neuen Albums:", {
      title: "Neues Album",
      confirmLabel: "Anlegen",
    });
    if (!name) return;
    void run(async () => {
      try {
        onOpenAlbum(await collectionsApi.createAlbum(name, []));
      } catch (e) {
        if (!(e instanceof HttpError && e.status === 409)) throw e;
        throw new Error(`„${name}“ gibt es schon.`);
      }
    });
  }

  async function rename(collection: Collection) {
    const name = await promptDialog("Neuer Name:", {
      title: `${kindName(collection)} umbenennen`,
      defaultValue: collection.name,
      confirmLabel: "Umbenennen",
    });
    if (name && name !== collection.name) void run(() => collectionsApi.update(collection.id, { name }));
  }

  async function remove(collection: Collection) {
    const kind = kindName(collection);
    const question =
      collection.kind === "album"
        ? `Album „${collection.name}“ löschen?\n\nDie Zusammenstellung und ihre Reihenfolge gehen verloren, die Bilder bleiben im Katalog.`
        : `Sammlung „${collection.name}“ löschen? Die Bilder bleiben unverändert.`;
    if (await confirmDialog(question, { title: `${kind} löschen`, confirmLabel: "Löschen", danger: true })) {
      void run(async () => {
        await collectionsApi.remove(collection.id);
        if (filters.album?.id === collection.id) onCloseAlbum();
      });
    }
  }

  const savedKeys = new Set(collections.filter((c) => c.kind === "filter").map((c) => filterKey(c.filter)));
  const recentOnly = recent.filter((f) => !savedKeys.has(filterKey(f)));

  return (
    <section className="max-h-[35%] shrink-0 overflow-y-auto border-b border-neutral-800 p-2" aria-label="Sammlungen">
      <div className="flex items-center px-1 pb-1">
        <FoldHeading folded={folded} onToggle={toggleFolded}>
          Sammlungen
        </FoldHeading>
        <button
          type="button"
          onClick={() => void createAlbum()}
          className="ml-auto shrink-0 rounded px-1.5 text-xs whitespace-nowrap text-fuchsia-300 hover:text-fuchsia-200"
          title="Ein leeres Album anlegen: Bilder von Hand zusammenstellen und ordnen"
        >
          + Album
        </button>
        <button
          type="button"
          onClick={() => void saveCurrent()}
          disabled={filters.album !== null || (isUnfiltered(filters) && filters.order === "taken_desc")}
          className="shrink-0 rounded px-1.5 text-xs whitespace-nowrap text-sky-400 hover:text-sky-300 disabled:text-neutral-600"
          aria-label="+ Filter speichern"
          title={
            filters.album
              ? "Ein gespeicherter Filter kann kein Album enthalten – zuerst das Album schließen"
              : "Den aktuellen Filter unter einem Namen speichern"
          }
        >
          + Filter
        </button>
      </div>
      {(error ?? stored.error) && <p className="m-1 rounded bg-red-950/60 p-1.5 text-xs text-red-200">{error ?? stored.error}</p>}
      {!folded && stored.list?.length === 0 && (
        <p className="px-2 pb-1 text-xs text-neutral-600">Noch keine – Filter setzen und speichern oder ein Album anlegen.</p>
      )}
      <ul className="text-sm" hidden={folded}>
        {collections.map((c) => (
          <li key={c.id} className="group flex items-center">
            <button
              type="button"
              onClick={() => (c.kind === "album" ? onOpenAlbum(c) : onApply(c.filter))}
              title={c.kind === "album" ? `Album mit ${c.images ?? 0} Bildern in eigener Reihenfolge` : describe(c.filter)}
              aria-label={c.name}
              className={itemClass(
                c.kind === "album" ? filters.album?.id === c.id : !filters.album && filterKey(c.filter) === current,
              )}
            >
              {c.kind === "album" && (
                <span className="text-fuchsia-300" aria-hidden="true">
                  ▦
                </span>
              )}
              <span className="truncate">{c.name}</span>
              {c.kind === "album" && (
                <span className="ml-auto text-xs text-neutral-500">{(c.images ?? 0).toLocaleString("de-DE")}</span>
              )}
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
                    className={itemClass(!filters.album && filterKey(f) === current)}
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
