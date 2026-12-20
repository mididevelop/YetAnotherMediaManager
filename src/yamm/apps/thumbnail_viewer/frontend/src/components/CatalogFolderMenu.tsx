import { useEffect } from "react";
import { PROTECTED_HINT, useProtectedFiles, useVariantFolder } from "../catalog";
import { useCatalogFolderActions, type FolderActionCallbacks } from "../hooks/useFolderActions";
import { MENU_ENTRY } from "./ActionMenu";
import { ContextMenu } from "./ContextMenu";
import { FOLDER_HINT, FolderHeading, MENU_LINE, variantEntry } from "./folderMenuParts";

/** What the folder view does for the catalog's tree: its dialogs live there. */
export type FolderViewCommand = "new" | "rename" | "move";

interface Props extends FolderActionCallbacks {
  /** the right-clicked folder and where (`null`: no menu open) */
  menu: { path: string; x: number; y: number } | null;
  onClose: () => void;
  /** the folder the catalog filter shows */
  filtered: string | null;
  /** Show only this folder in the catalog. */
  onFilter: (folder: string) => void;
  /** Open the folder view on the folder, optionally running one of its commands. */
  onFolderView: (folder: string, command?: FolderViewCommand) => void;
  /** a deletion runs: what it does (`null`: none) */
  onProgress: (progress: string | null) => void;
}

const IN_FOLDER_VIEW = " (in der Ordneransicht)";

/**
 * The context menu of a folder in the catalog's folder tree (right click, spec:
 * kontextmenue): show it, the actions of "📁 Ordner ▾" (series, variants, remove from the
 * catalog, delete) and the folder view's file manager (new folder, rename, move), which
 * opens the folder view. It stays mounted, so a deletion reports when it ends.
 */
export function CatalogFolderMenu({ menu, onClose, filtered, onFilter, onFolderView, onProgress, ...callbacks }: Props) {
  const protectedFiles = useProtectedFiles();
  const actions = useCatalogFolderActions(callbacks);
  const variants = useVariantFolder(menu?.path ?? "");

  useEffect(() => onProgress(actions.progress), [actions.progress, onProgress]);

  if (!menu) return null;
  const folder = menu.path;
  const variant = variantEntry(variants.entry, folder);

  const entry = (label: string, run: () => void, title?: string, disabled = false, tone = "") => (
    <button type="button" data-closes disabled={disabled} onClick={run} title={title} className={`${MENU_ENTRY} ${tone}`}>
      {label}
    </button>
  );
  const fileHint = (hint: string) => (protectedFiles ? PROTECTED_HINT : hint + IN_FOLDER_VIEW);
  return (
    <ContextMenu x={menu.x} y={menu.y} label="Aktionen für den Ordner" onClose={onClose}>
      <FolderHeading folder={folder} />
      {entry("Nur diesen Ordner zeigen", () => onFilter(folder), "Den Katalog auf die Bilder direkt in diesem Ordner filtern", filtered === folder)}
      {entry("📂 In der Ordneransicht öffnen", () => onFolderView(folder))}
      {MENU_LINE}
      {entry("+ Neuer Ordner …", () => onFolderView(folder, "new"), fileHint(FOLDER_HINT.new), protectedFiles)}
      {entry("✎ Umbenennen …", () => onFolderView(folder, "rename"), fileHint(FOLDER_HINT.rename), protectedFiles)}
      {entry("➜ Verschieben …", () => onFolderView(folder, "move"), fileHint(FOLDER_HINT.move), protectedFiles)}
      {MENU_LINE}
      {entry("▤ Ordner als Serie", () => void actions.series(folder, false), FOLDER_HINT.series)}
      {entry("▤ Je Unterordner eine Serie", () => void actions.series(folder, true), FOLDER_HINT.subfolderSeries)}
      {variants.set &&
        entry(variant.label, () => variants.set?.(variants.entry ?? folder, !variants.entry), variant.hint, false, "text-teal-200")}
      {MENU_LINE}
      {entry(
        "⊖ Aus Katalog entfernen …",
        () => void actions.uncatalog(folder),
        FOLDER_HINT.remove,
        actions.uncatalogBusy,
        "text-amber-200",
      )}
      {entry(
        "🗑 Ordner löschen …",
        () => actions.remove(folder),
        protectedFiles ? PROTECTED_HINT : FOLDER_HINT.delete,
        actions.removeBusy || protectedFiles,
        "text-red-200",
      )}
    </ContextMenu>
  );
}
