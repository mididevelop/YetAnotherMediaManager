import { formatCount } from "@yamm/ui";
import { describeAdded, MAX_ALBUM } from "../albums.ts";
import { collectionsApi } from "../api";
import { confirmDialog } from "../components/Dialogs";
import type { AlbumSort, CatalogImage, Collection, Filters } from "../types";
import type { Busy } from "./useBusy";
import type { Collections } from "./useCollections";
import { useReorder } from "./useReorder";

interface Options {
  filters: Filters;
  collections: Collections;
  images: CatalogImage[];
  total: number | null;
  selected: Set<number>;
  run: Busy["run"];
  setNotice: (notice: string) => void;
  setSelected: (selected: Set<number>) => void;
  setImages: (update: (current: CatalogImage[]) => CatalogImage[]) => void;
  setTotal: (update: (current: number | null) => number | null) => void;
  /** Load the first page anew. */
  reload: () => void;
}

/** What the catalog grid does with albums: add and take out images, change their order. */
export function useAlbumActions({
  filters,
  collections,
  images,
  total,
  selected,
  run,
  setNotice,
  setSelected,
  setImages,
  setTotal,
  reload,
}: Options) {
  const shown = filters.album;
  /** The opened album as the server has it (`undefined`: none open, deleted or still loading). */
  const album = shown ? collections.list?.find((c) => c.id === shown.id && c.kind === "album") : undefined;

  const reorder = useReorder({
    images,
    total,
    selected,
    run,
    setImages,
    reload,
    send: (ids, beforeId) => collectionsApi.moveImages(shown!.id, ids, beforeId),
  });

  function checkSize(ids: number[]) {
    if (ids.length > MAX_ALBUM) {
      throw new Error(`Ein Album fasst höchstens ${formatCount(MAX_ALBUM)} Bilder.`);
    }
  }

  /** The album got its images: say so and let go of the selection. */
  function added(target: Pick<Collection, "id" | "name">, count: number, present: number) {
    setNotice(describeAdded(target.name, count, present));
    setSelected(new Set());
    collections.reload();
    if (count && shown?.id === target.id) reload();
  }

  /** Append `ids` to an album (throws the server's answer on an error). */
  async function addTo(target: Collection, ids: number[]) {
    checkSize(ids);
    const result = await collectionsApi.addImages(target.id, ids);
    added(result.collection, result.added, result.present);
  }

  /** Make an album of `ids` in this order (throws the server's answer on an error). */
  async function addToNew(name: string, ids: number[]) {
    checkSize(ids);
    const created = await collectionsApi.createAlbum(name, ids);
    added(created, created.images ?? 0, 0);
  }

  /** Take the selection out of the opened album; the images stay in the catalog. */
  async function takeOut() {
    if (!shown) return;
    const gone = new Set(selected);
    await run(async () => {
      await collectionsApi.takeImages(shown.id, [...gone]);
      setImages((current) => current.filter((img) => !gone.has(img.id)));
      setTotal((t) => (t === null ? t : t - gone.size));
      setSelected(new Set());
      setNotice(`${gone.size} Bild(er) aus dem Album „${shown.name}“ genommen; sie bleiben im Katalog.`);
      collections.reload();
    });
  }

  /** Write the order of the whole album anew; the one made by hand is lost, so ask first. */
  async function sort(by: AlbumSort) {
    if (!shown) return;
    if (by !== "reverse") {
      const how = by === "name" ? "nach Ordner und Dateiname" : "nach Aufnahmedatum";
      const ok = await confirmDialog(
        `Das Album „${shown.name}“ ${how} sortieren?\n\nDie jetzige Reihenfolge geht verloren und lässt sich nicht zurückholen.`,
        { title: "Album sortieren", confirmLabel: "Sortieren", danger: true },
      );
      if (!ok) return;
    }
    await run(async () => {
      await collectionsApi.sortAlbum(shown.id, by);
      reload();
    });
  }

  return { album, reorder, addTo, addToNew, takeOut, sort };
}
