import { moveBlock, moveTarget } from "../series";
import type { CatalogImage } from "../types";
import type { Busy } from "./useBusy";

export type MoveWay = "first" | "left" | "right" | "last";

interface Options {
  /** The loaded images, in the order being changed. */
  images: CatalogImage[];
  total: number | null;
  selected: Set<number>;
  run: Busy["run"];
  setImages: (update: (current: CatalogImage[]) => CatalogImage[]) => void;
  /** Load the first page anew. */
  reload: () => void;
  /** Store the new place of `ids`: before `beforeId` (`null`: at the end). */
  send: (ids: number[], beforeId: number | null) => Promise<unknown>;
}

/** Change the order of the images shown (an opened series or album) by dragging or with buttons. */
export function useReorder({ images, total, selected, run, setImages, reload, send }: Options) {
  /** The images are loaded completely. */
  const fullyLoaded = total !== null && images.length === total;

  /** Move `ids` before `beforeId` (`null`: to the end), keeping the selection. */
  async function move(ids: Set<number>, beforeId: number | null) {
    await run(async () => {
      await send([...ids], beforeId);
      const loaded = new Set(images.map((img) => img.id));
      if (![...ids].every((id) => loaded.has(id))) reload();
      else if (beforeId !== null || fullyLoaded) setImages((current) => moveBlock(current, ids, beforeId));
      // the end is not loaded yet: they come with the last page
      else setImages((current) => current.filter((img) => !ids.has(img.id)));
    });
  }

  /** Whether the selection can move `way`. */
  function canMove(way: MoveWay): boolean {
    const before = moveTarget(images, selected, way);
    return before !== undefined && !(way === "right" && before === null && !fullyLoaded);
  }

  function moveSelected(way: MoveWay) {
    if (!canMove(way)) return;
    void move(selected, moveTarget(images, selected, way)!);
  }

  return { fullyLoaded, move, canMove, moveSelected };
}
