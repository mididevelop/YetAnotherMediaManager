import { formatBytes } from "@yamm/ui";
import { useCallback, useState } from "react";
import { catalogApi, filesApi, seriesApi } from "../api";
import { confirmDialog } from "../components/Dialogs";
import type { CatalogJob } from "../types";
import { useJob } from "./useJob";

const fmt = (v: unknown) => Number(v ?? 0).toLocaleString("de-DE");
const plural = (n: number, one: string, many: string) => `${fmt(n)} ${n === 1 ? one : many}`;
const baseName = (path: string) => path.split("/").filter(Boolean).pop() ?? path;

/**
 * "Ordner als Serie": the catalog images of a folder become one series named after the
 * folder, ordered by file name; with `subfolders` every sub-folder becomes its own.
 * `make` asks first and resolves the outcome as a sentence (`null` when cancelled).
 */
export function useFolderSeries(onMade: () => void) {
  const make = useCallback(
    async (folder: string, subfolders: boolean): Promise<string | null> => {
      const ok = await confirmDialog(
        subfolders
          ? `Die Katalogbilder von ${folder} und jedem Unterordner jeweils als Serie zusammenfassen (benannt nach dem Ordner)? Sie verlassen ihre bisherigen Serien; die Reihenfolge folgt dem Dateinamen.`
          : `Die Katalogbilder von ${folder} als Serie „${baseName(folder)}“ zusammenfassen? Sie verlassen ihre bisherigen Serien; die Reihenfolge folgt dem Dateinamen.`,
      );
      if (!ok) return null;
      try {
        const { count } = await seriesApi.fromFolder(folder, subfolders);
        onMade();
        return count === 0 ? "Keine Serie angelegt (weniger als zwei Katalogbilder)." : `${count} Serie(n) angelegt.`;
      } catch (err) {
        return err instanceof Error ? err.message : String(err);
      }
    },
    [onMade],
  );
  return make;
}

/** The sentence of a finished deletion job. */
export function folderDeleteOutcome(job: CatalogJob): string {
  if (job.status !== "done" || !job.result) return job.error ?? "Ordner löschen fehlgeschlagen.";
  return (
    `Gelöscht: ${baseName(String(job.params.folder ?? ""))} · ` +
    `${plural(Number(job.result.images), "Katalogbild", "Katalogbilder")} · ` +
    `${plural(Number(job.result.files), "Datei", "Dateien")} im Papierkorb`
  );
}

/**
 * "Ordner löschen …": the folder with its sub-folders and every file in it goes into the
 * trash folder; its catalog images leave the catalog (with their sidecars and prompt
 * JSON, like deleting images). `ask` shows the counts first; the deletion runs as a
 * catalog job (`folder-delete`). `onDone` gets every job finished here.
 */
export function useFolderDelete(onDone: (job: CatalogJob) => void) {
  const [error, setError] = useState<string | null>(null);
  // only a deletion started here reports (not the last one of an earlier visit)
  const [started, setStarted] = useState(false);
  const done = useCallback((job: CatalogJob) => onDone(job), [onDone]);
  const job = useJob("folder-delete", done);

  async function ask(folder: string) {
    setError(null);
    try {
      const plan = await filesApi.deleteFolderPreview(folder);
      const parts = [
        plan.images > 0 && `${plural(plan.images, "Katalogbild", "Katalogbilder")} (verlassen den Katalog)`,
        `${plural(plan.files, "Datei", "Dateien")} (${formatBytes(plan.size)})`,
        plan.folders > 0 && plural(plan.folders, "Unterordner", "Unterordner"),
      ].filter(Boolean);
      const ok = await confirmDialog(
        `${plan.folder}\n\nDen Ordner mit allem darin löschen? ${parts.join(", ")} wandern in den Papierkorb-Ordner ${plan.trash_dir}; zurückholen lässt er sich, indem man ihn von dort zurückverschiebt.`,
        { title: "Ordner löschen", confirmLabel: "Ordner löschen", danger: true },
      );
      if (!ok) return;
      setStarted(true);
      job.start(() => filesApi.deleteFolder(folder));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const current = started || job.running ? job.job : null;
  /** what the running job is doing, for a button label or a status line */
  const progress =
    current?.status === "queued"
      ? "Wartet, bis die laufende Aufgabe fertig ist …"
      : current?.status === "running"
        ? `Lösche … ${fmt(current.progress?.done)}/${fmt(current.progress?.total)} Katalogbilder`
        : null;
  return {
    ask,
    busy: job.running,
    progress,
    /** the outcome of a deletion started here, once it finished */
    outcome: current && !job.running ? folderDeleteOutcome(current) : null,
    error: error ?? (started ? job.error : null),
  };
}

/**
 * "Ordner aus Katalog entfernen …": every catalog image below the folder (sub-folders
 * included) leaves the catalog, the folder and the watched folders below it are no
 * longer watched; no file is touched. `ask` shows the counts first and resolves the
 * outcome as a sentence (`null` when cancelled); `onRemoved` follows a removal.
 */
export function useFolderRemove(onRemoved: (folder: string) => void) {
  const [busy, setBusy] = useState(false);
  const ask = useCallback(
    async (folder: string): Promise<{ text: string; failed: boolean } | null> => {
      setBusy(true);
      try {
        const plan = await catalogApi.removeFolderPreview(folder);
        if (plan.images === 0 && plan.watches === 0) {
          return { text: `${baseName(plan.folder)}: keine Katalogbilder darin.`, failed: false };
        }
        const watched =
          plan.watches > 0
            ? ` Die Ordnerüberwachung endet (${plural(plan.watches, "überwachter Ordner", "überwachte Ordner")}).`
            : "";
        const ok = await confirmDialog(
          `${plan.folder}\n\n${plural(plan.images, "Katalogbild", "Katalogbilder")} (mit Unterordnern) aus dem Katalog entfernen? ` +
            `Tags, Bewertungen und Felder dieser Bilder gehen verloren; die Dateien bleiben unberührt, ` +
            `ein erneuter Import nimmt sie wieder auf.${watched}`,
          { title: "Ordner aus Katalog entfernen", confirmLabel: "Entfernen", danger: true },
        );
        if (!ok) return null;
        const done = await catalogApi.removeFolder(folder);
        onRemoved(done.folder);
        return {
          text: `Aus dem Katalog entfernt: ${baseName(done.folder)} · ${plural(done.images, "Katalogbild", "Katalogbilder")} (Dateien bleiben)`,
          failed: false,
        };
      } catch (e) {
        return { text: (e as Error).message, failed: true };
      } finally {
        setBusy(false);
      }
    },
    [onRemoved],
  );
  return { ask, busy };
}
