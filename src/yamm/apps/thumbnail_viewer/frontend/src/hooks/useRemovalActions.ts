import { catalogApi } from "../api";
import { confirmDialog } from "../components/Dialogs";
import { confirmDelete, describeFiles } from "../deletion";
import { joinablePair } from "../pairs";
import type { CatalogImage } from "../types";
import type { Busy } from "./useBusy";

interface Options {
  images: CatalogImage[];
  /** Number of images selected (stacks count once). */
  selectedCount: number;
  /** The selection with whole stacks; null (and an error shown) when that fails. */
  selectionIds: () => Promise<number[] | null>;
  run: Busy["run"];
  setError: Busy["setError"];
  setNotice: (notice: string) => void;
  /** Drop `gone` from the loaded images and the selection. */
  dropImages: (gone: Set<number>) => void;
  /** Reload `ids` from the server and replace them in place. */
  refreshImages: (ids: number[]) => void;
  /** Load the first page anew (the pages changed). */
  reload: () => void;
}

/** Remove images from the catalog, delete them into the trash folder, restore originals. */
export function useRemovalActions({
  images,
  selectedCount,
  selectionIds,
  run,
  setError,
  setNotice,
  dropImages,
  refreshImages,
  reload,
}: Options) {
  async function restoreOriginals(ids: number[]) {
    const upscaled = images.filter((img) => ids.includes(img.id) && img.original);
    if (!upscaled.length) return;
    const question =
      upscaled.length === 1
        ? `Original von „${upscaled[0].filename}“ wiederherstellen?`
        : `Originale von ${upscaled.length} Bildern wiederherstellen?`;
    const ok = await confirmDialog(`${question}\n\nDie hochskalierten Dateien werden in den Papierkorb-Ordner verschoben.`, {
      title: "Original wiederherstellen",
      confirmLabel: "Wiederherstellen",
    });
    if (!ok) return;
    await run(async () => {
      const result = await catalogApi.restoreOriginal(upscaled.map((img) => img.id));
      const failed = Object.entries(result.failed);
      setNotice(`${result.restored} Original${result.restored === 1 ? "" : "e"} wiederhergestellt.`);
      if (failed.length) setError(`Nicht wiederhergestellt: ${failed.map(([p, e]) => `${p}: ${e}`).join("; ")}`);
      refreshImages(upscaled.map((img) => img.id));
    });
  }

  async function removeSelected() {
    const ids = await selectionIds();
    if (!ids) return;
    const stacked = ids.length > selectedCount;
    const stacks = stacked ? ` (${selectedCount} ausgewählt, dazu alle Bilder ihrer Serien)` : "";
    const ok = await confirmDialog(
      `${ids.length} Bild(er)${stacks} aus dem Katalog entfernen?\n\nDie Dateien und ihre JSON-/XMP-Dateien bleiben ` +
        "erhalten. Ein späterer Ordnerimport nimmt sie wieder auf, der Darktable-Import nicht.",
      { title: "Aus dem Katalog entfernen", confirmLabel: "Entfernen", danger: true },
    );
    if (!ok) return;
    await run(async () => {
      const result = await catalogApi.removeImages(ids);
      setNotice(`${result.removed} Bild(er) aus dem Katalog entfernt.`);
      dropImages(new Set(ids));
      if (stacked) reload(); // stacks: the pages change
    });
  }

  async function deleteSelected() {
    const ids = await selectionIds();
    if (!ids) return;
    const stacked = ids.length > selectedCount;
    await run(async () => {
      const choice = await confirmDelete(ids);
      if (!choice) return;
      const result = await catalogApi.deleteImages(ids, choice.withOriginals);
      const failed = Object.entries(result.failed);
      const failedPaths = new Set(failed.map(([path]) => path));
      setNotice(`Gelöscht – nach ${result.trash_dir} verschoben: ${describeFiles(Object.keys(result.moved))}.`);
      if (failed.length) setError(`Nicht gelöscht: ${failed.map(([p, e]) => `${p}: ${e}`).join("; ")}`);
      // every catalog row of a deleted file goes (all Darktable versions)
      const deletedPaths = new Set(
        images.filter((img) => ids.includes(img.id) && !failedPaths.has(img.path)).map((img) => img.path),
      );
      dropImages(new Set(images.filter((img) => deletedPaths.has(img.path)).map((img) => img.id)));
      if (stacked) reload(); // stacks: the pages change
    });
  }

  /** "Begleitbild lösen": the JPEGs of the pairs among `ids` become entries of their own. */
  async function detachCompanions(ids: number[]) {
    const pairs = images.filter((img) => ids.includes(img.id) && img.companion);
    if (!pairs.length) return;
    const ok = await confirmDialog(
      `${pairs.length === 1 ? `Das JPEG „${pairs[0].companion?.filename}“` : `Die JPEGs von ${pairs.length} Paaren`} als ` +
        "eigene Einträge in den Katalog aufnehmen?\n\nSie bekommen eine Kopie von Bewertung, Farben, Tags und Feldern; " +
        "die RAW-Datei bleibt allein. Keine Datei wird verändert.",
      { title: "Begleitbild lösen", confirmLabel: "Lösen" },
    );
    if (!ok) return;
    await run(async () => {
      const result = await catalogApi.detachCompanion(pairs.map((img) => img.id));
      setNotice(`${result.detached.length} Begleitbild${result.detached.length === 1 ? "" : "er"} gelöst.`);
      reload(); // the JPEGs' new entries join the pages
    });
  }

  /** "zu Paar verbinden": the entries of a RAW file and its JPEG become one. */
  async function joinPair(selection: CatalogImage[]) {
    const pair = joinablePair(selection);
    if (!pair) return;
    const [raw, jpeg] = pair;
    const ok = await confirmDialog(
      `„${raw.filename}“ und „${jpeg.filename}“ zu einem Paar verbinden?\n\nDer Eintrag der RAW-Datei bleibt: ` +
        "ihre Bewertung, Farben und Texte gehen vor, Lücken füllt das JPEG, die Tags beider werden vereinigt. " +
        "Der Eintrag des JPEGs entfällt; keine Datei wird verändert.",
      { title: "Zu Paar verbinden", confirmLabel: "Verbinden" },
    );
    if (!ok) return;
    await run(async () => {
      const result = await catalogApi.joinPair([raw.id, jpeg.id]);
      setNotice(`${raw.filename} und ${jpeg.filename} sind jetzt ein Paar.`);
      dropImages(new Set([result.dropped_id]));
      refreshImages([result.image_id]);
    });
  }

  return { restoreOriginals, removeSelected, deleteSelected, detachCompanions, joinPair };
}
