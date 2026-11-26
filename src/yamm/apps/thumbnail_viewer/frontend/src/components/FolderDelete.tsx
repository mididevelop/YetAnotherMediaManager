import { formatBytes } from "@yamm/ui";
import { useCallback, useState } from "react";
import { filesApi } from "../api";
import { PROTECTED_HINT, useProtectedFiles } from "../catalog";
import { useJob } from "../hooks/useJob";
import type { CatalogJob } from "../types";
import { confirmDialog } from "./Dialogs";

interface Props {
  /** the folder to delete with everything in it (`null`: only the outcome of the last deletion shows) */
  folder: string | null;
  /** the job finished (`status` "done": the folder is gone): reload the catalog */
  onDeleted: (job: CatalogJob) => void;
  disabled?: boolean;
  className?: string;
}

const fmt = (v: unknown) => Number(v ?? 0).toLocaleString("de-DE");
const plural = (n: number, one: string, many: string) => `${fmt(n)} ${n === 1 ? one : many}`;

/**
 * "Ordner löschen …": the folder with its sub-folders and every file in it goes into the
 * trash folder; its catalog images leave the catalog (with their sidecars and prompt
 * JSON, like deleting images). A question with the counts comes first; the deletion runs
 * as a catalog job (`folder-delete`).
 */
export function FolderDelete({ folder, onDeleted, disabled, className = "" }: Props) {
  const protectedFiles = useProtectedFiles();
  const [error, setError] = useState<string | null>(null);
  // only a deletion started here reports its outcome (not the last one of an earlier visit)
  const [started, setStarted] = useState(false);
  const done = useCallback((job: CatalogJob) => onDeleted(job), [onDeleted]);
  const job = useJob("folder-delete", done);
  const busy = job.running;

  async function ask() {
    if (!folder) return;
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

  const current = started || busy ? job.job : null;
  const result = current?.status === "done" && current.result ? current.result : null;
  const failure = error ?? (started ? job.error : null);
  if (!folder && !current && !failure) return null;
  return (
    <span className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-neutral-400 ${className}`}>
      {folder && (
        <button
          type="button"
          onClick={() => void ask()}
          disabled={disabled || busy || protectedFiles}
          title={
            protectedFiles
              ? PROTECTED_HINT
              : "Den Ordner samt Unterordnern und allen Dateien in den Papierkorb-Ordner verschieben"
          }
          className="rounded-md border border-red-800 px-2 py-1 text-red-200 hover:bg-red-900/50 disabled:opacity-50"
        >
          🗑 Ordner löschen …
        </button>
      )}
      {(current || failure) && (
        <span role="status">
          {current?.status === "queued" && <span className="text-amber-300/80">Wartet, bis die laufende Aufgabe fertig ist …</span>}
          {current?.status === "running" && (
            <span className="text-sky-300">
              Lösche … {fmt(current.progress?.done)}/{fmt(current.progress?.total)} Katalogbilder
            </span>
          )}
          {result && (
            <span>
              Gelöscht: {String(current?.params.folder ?? "").split("/").pop()} ·{" "}
              {plural(Number(result.images), "Katalogbild", "Katalogbilder")} ·{" "}
              {plural(Number(result.files), "Datei", "Dateien")} im Papierkorb
            </span>
          )}
          {failure && <span className="text-red-300">{failure}</span>}
        </span>
      )}
    </span>
  );
}
