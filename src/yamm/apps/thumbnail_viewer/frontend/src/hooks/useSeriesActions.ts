import { useMemo } from "react";
import { seriesApi } from "../api";
import { confirmDialog, promptDialog } from "../components/Dialogs";
import { moveBlock, moveTarget } from "../series";
import type { CatalogImage, Filters, SeriesInfo } from "../types";
import type { Busy } from "./useBusy";

type MoveWay = "first" | "left" | "right" | "last";

const dateTime = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium", timeStyle: "medium" });

interface Options {
  filters: Filters;
  /** The opened series (`filters.series`) with its size and cover. */
  series: SeriesInfo | null;
  images: CatalogImage[];
  total: number | null;
  selected: Set<number>;
  selectedImages: CatalogImage[];
  /** A selected stack stands for all images of its series. */
  stackActive: boolean;
  run: Busy["run"];
  setNotice: (notice: string) => void;
  setSelected: (selected: Set<number>) => void;
  setCursor: (cursor: number | null) => void;
  setImages: (update: (current: CatalogImage[]) => CatalogImage[]) => void;
  /** Load the first page anew (the stacks changed). */
  reload: () => void;
  onOpenSeries: (series: { id: number; name: string }) => void;
  onCloseSeries: () => void;
}

/** What the catalog grid does with series: make, join, split, rename, dissolve and reorder them. */
export function useSeriesActions({
  filters,
  series,
  images,
  total,
  selected,
  selectedImages,
  stackActive,
  run,
  setNotice,
  setSelected,
  setCursor,
  setImages,
  reload,
  onOpenSeries,
  onCloseSeries,
}: Options) {
  /** Run a series change, show `done(result)` and load the stacks anew. */
  function changeSeries<T>(action: () => Promise<T>, done: (result: T) => string): Promise<boolean> {
    return run(async () => {
      const result = await action();
      setNotice(done(result));
      // the stacks change: load the pages anew (the notice stays)
      setSelected(new Set());
      setCursor(null);
      reload();
    });
  }

  async function makeSeries() {
    const ids = [...selected];
    const first = selectedImages
      .map((img) => img.taken_at)
      .filter((t) => t !== null)
      .sort()[0];
    const name = await promptDialog(`${ids.length} Bilder als Serie zusammenfassen. Name der Serie:`, {
      title: "Als Serie",
      defaultValue: `Serie · ${first ? dateTime.format(new Date(first)) : ids.length + " Bilder"}`,
      confirmLabel: "Serie anlegen",
    });
    if (!name) return;
    await changeSeries(
      () => seriesApi.create(ids, name),
      (created) => `Serie „${created.name}“ mit ${created.size} Bildern angelegt.`,
    );
  }

  async function leaveSeries() {
    const ids = [...selected];
    await changeSeries(
      () => seriesApi.leave(ids),
      (result) => `${result.count} Bild(er) aus ihrer Serie gelöst.`,
    );
  }

  async function setCover() {
    const image = selectedImages[0];
    if (!image?.series) return;
    await changeSeries(
      () => seriesApi.change(image.series!.id, { cover_id: image.id }),
      () => `${image.filename} ist jetzt das Titelbild.`,
    );
  }

  async function renameSeries() {
    if (!series) return;
    const name = await promptDialog("Neuer Name der Serie:", {
      title: "Serie umbenennen",
      defaultValue: series.name,
      confirmLabel: "Umbenennen",
    });
    if (!name || name === series.name) return;
    const ok = await changeSeries(
      () => seriesApi.change(series.id, { name }),
      (changed) => `Serie heißt jetzt „${changed.name}“.`,
    );
    if (ok) onOpenSeries({ id: series.id, name });
  }

  async function dissolveSeries() {
    if (!series) return;
    const ok = await confirmDialog(`Serie „${series.name}“ auflösen?\n\nDie ${series.size} Bilder bleiben im Katalog.`, {
      title: "Serie auflösen",
      confirmLabel: "Auflösen",
      danger: true,
    });
    if (!ok) return;
    if (await changeSeries(() => seriesApi.dissolve(series.id), () => `Serie „${series.name}“ aufgelöst.`)) {
      onCloseSeries();
    }
  }

  /**
   * What "zur Serie hinzufügen" does with the selection: the series of the first selected
   * image receives the other selected images; whole stacks (series) are merged into it.
   */
  const joinPlan = useMemo(() => {
    if (selected.size !== selectedImages.length || filters.series !== null) return null;
    const target = selectedImages.find((img) => img.series)?.series;
    if (!target) return null;
    const mergeIds: number[] = [];
    const imageIds: number[] = [];
    for (const img of selectedImages) {
      if (img.series?.id === target.id) continue;
      if (img.series && stackActive) {
        if (!mergeIds.includes(img.series.id)) mergeIds.push(img.series.id);
      } else {
        imageIds.push(img.id);
      }
    }
    return mergeIds.length + imageIds.length === 0 ? null : { target, mergeIds, imageIds };
  }, [selected.size, selectedImages, filters.series, stackActive]);

  async function joinSeries() {
    if (!joinPlan) return;
    const { target, mergeIds, imageIds } = joinPlan;
    await changeSeries(
      () => seriesApi.add(target.id, { imageIds, mergeIds }),
      (info) => `Serie „${info.name}“ hat jetzt ${info.size} Bilder.`,
    );
  }

  async function splitSeries() {
    const image = selectedImages[0];
    if (!series || !image) return;
    const name = await promptDialog(
      `Die Serie „${series.name}“ ab ${image.filename} teilen: dieses Bild und alle folgenden bilden eine neue Serie. Name der neuen Serie:`,
      { title: "Serie teilen", defaultValue: `${series.name} (2)`, confirmLabel: "Teilen" },
    );
    if (!name) return;
    await changeSeries(
      () => seriesApi.split(series.id, image.id, name),
      (created) => `Neue Serie „${created.name}“ mit ${created.size} Bildern abgetrennt.`,
    );
  }

  /** The images are loaded completely (their order can be changed here). */
  const fullyLoaded = total !== null && images.length === total;

  /** Move `ids` of the opened series before `beforeId` (`null`: to the end), keeping the selection. */
  async function moveInSeries(ids: Set<number>, beforeId: number | null) {
    if (!series) return;
    await run(async () => {
      await seriesApi.move(series.id, [...ids], beforeId);
      if (images.length === total) {
        setImages((current) => moveBlock(current, ids, beforeId));
      } else {
        reload();
      }
    });
  }

  /** Whether the selection can move `way` in the opened series. */
  function canMove(way: MoveWay): boolean {
    const before = moveTarget(images, selected, way);
    return before !== undefined && !(way === "right" && before === null && !fullyLoaded);
  }

  function moveSelected(way: MoveWay) {
    if (!canMove(way)) return;
    void moveInSeries(selected, moveTarget(images, selected, way)!);
  }

  return {
    joinPlan,
    fullyLoaded,
    makeSeries,
    leaveSeries,
    setCover,
    renameSeries,
    dissolveSeries,
    joinSeries,
    splitSeries,
    moveInSeries,
    canMove,
    moveSelected,
  };
}
