import { useCallback, useEffect } from "react";
import { PROTECTED_HINT, useProtectedFiles, useVariantFolder } from "../catalog";
import { folderDeleteOutcome, useFolderDelete, useFolderRemove, useFolderSeries } from "../hooks/useFolderActions";
import type { CatalogJob } from "../types";
import { MENU_ENTRY } from "./ActionMenu";
import { ContextMenu } from "./ContextMenu";

/** What the folder view does for the catalog's tree: its dialogs live there. */
export type FolderViewCommand = "new" | "rename" | "move";

interface Props {
  /** the right-clicked folder and where (`null`: no menu open) */
  menu: { path: string; x: number; y: number } | null;
  onClose: () => void;
  /** the folder the catalog filter shows */
  filtered: string | null;
  /** Show only this folder in the catalog. */
  onFilter: (folder: string) => void;
  /** Open the folder view on the folder, optionally running one of its commands. */
  onFolderView: (folder: string, command?: FolderViewCommand) => void;
  onSeriesMade: () => void;
  onFolderDeleted: (folder: string, gone: boolean) => void;
  onFolderRemoved: (folder: string) => void;
  /** the outcome of an action, as a sentence */
  onNote: (text: string, failed: boolean) => void;
  /** a deletion runs: what it does (`null`: none) */
  onProgress: (progress: string | null) => void;
}

const HEADING = "truncate px-3 py-1 text-xs text-neutral-400";
const LINE = <hr className="my-1 border-neutral-800" />;
const baseName = (path: string) => path.split("/").filter(Boolean).pop() ?? path;

/**
 * The context menu of a folder in the catalog's folder tree (right click, spec:
 * kontextmenue): show it, the actions of "📁 Ordner ▾" (series, variants, remove from the
 * catalog, delete) and the folder view's file manager (new folder, rename, move), which
 * opens the folder view. It stays mounted, so a deletion reports when it ends.
 */
export function CatalogFolderMenu({
  menu,
  onClose,
  filtered,
  onFilter,
  onFolderView,
  onSeriesMade,
  onFolderDeleted,
  onFolderRemoved,
  onNote,
  onProgress,
}: Props) {
  const protectedFiles = useProtectedFiles();
  const makeSeries = useFolderSeries(onSeriesMade);
  const finished = useCallback(
    (job: CatalogJob) => {
      const gone = job.status === "done";
      onNote(folderDeleteOutcome(job), !gone);
      onFolderDeleted(String(job.params.folder), gone);
    },
    [onNote, onFolderDeleted],
  );
  const deletion = useFolderDelete(finished);
  const removal = useFolderRemove(onFolderRemoved);
  const variants = useVariantFolder(menu?.path ?? "");

  useEffect(() => onProgress(deletion.progress), [deletion.progress, onProgress]);
  useEffect(() => {
    if (deletion.error) onNote(deletion.error, true);
  }, [deletion.error, onNote]);

  if (!menu) return null;
  const folder = menu.path;

  async function series(subfolders: boolean) {
    const note = await makeSeries(folder, subfolders);
    if (note) onNote(note, false);
  }

  async function uncatalog() {
    const note = await removal.ask(folder);
    if (note) onNote(note.text, note.failed);
  }

  const entry = (label: string, run: () => void, title?: string, disabled = false, tone = "") => (
    <button type="button" data-closes disabled={disabled} onClick={run} title={title} className={`${MENU_ENTRY} ${tone}`}>
      {label}
    </button>
  );
  return (
    <ContextMenu x={menu.x} y={menu.y} label="Aktionen für den Ordner" onClose={onClose}>
      <p className={HEADING} title={folder}>
        📁 {baseName(folder)}
      </p>
      {entry("Nur diesen Ordner zeigen", () => onFilter(folder), "Den Katalog auf die Bilder direkt in diesem Ordner filtern", filtered === folder)}
      {entry("📂 In der Ordneransicht öffnen", () => onFolderView(folder))}
      {LINE}
      {entry("+ Neuer Ordner …", () => onFolderView(folder, "new"), "Einen Unterordner anlegen (in der Ordneransicht)", protectedFiles)}
      {entry(
        "✎ Umbenennen …",
        () => onFolderView(folder, "rename"),
        protectedFiles ? PROTECTED_HINT : "Die Katalogbilder darin behalten Tags, Bewertungen und Prompts (in der Ordneransicht)",
        protectedFiles,
      )}
      {entry(
        "➜ Verschieben …",
        () => onFolderView(folder, "move"),
        protectedFiles ? PROTECTED_HINT : "Ordner mit allem darin verschieben (in der Ordneransicht)",
        protectedFiles,
      )}
      {LINE}
      {entry("▤ Ordner als Serie", () => void series(false), "Katalogbilder zu einer Serie mit dem Ordnernamen, nach Dateiname")}
      {entry("▤ Je Unterordner eine Serie", () => void series(true), "Der Ordner und jeder Unterordner werden je eine Serie")}
      {variants.set &&
        entry(
          variants.entry ? "≠ Varianten-Ordner aufheben" : "≠ Keine Duplikate untereinander",
          () => variants.set?.(variants.entry ?? folder, !variants.entry),
          variants.entry
            ? variants.entry === folder
              ? "Der Duplikat-Scan vergleicht die Bilder wieder untereinander"
              : `Markiert ist ${baseName(variants.entry)} (gilt auch für diesen Ordner)`
            : "Der Duplikat-Scan meldet Bilder hier und darunter nicht untereinander, nur Kopien anderswo",
          false,
          "text-teal-200",
        )}
      {LINE}
      {entry(
        "⊖ Aus Katalog entfernen …",
        () => void uncatalog(),
        "Die Katalogbilder des Ordners samt Unterordnern aus dem Katalog entfernen; die Dateien bleiben",
        removal.busy || deletion.busy,
        "text-amber-200",
      )}
      {entry(
        "🗑 Ordner löschen …",
        () => void deletion.ask(folder),
        protectedFiles ? PROTECTED_HINT : "Den Ordner samt Unterordnern und allen Dateien in den Papierkorb-Ordner verschieben",
        deletion.busy || protectedFiles,
        "text-red-200",
      )}
    </ContextMenu>
  );
}
