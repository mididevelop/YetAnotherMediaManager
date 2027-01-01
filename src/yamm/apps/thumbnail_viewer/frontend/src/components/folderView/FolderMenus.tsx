import { formatCount } from "@yamm/ui";
import { PROTECTED_HINT, useProtectedFiles } from "../../catalog";
import { baseName } from "../../paths";
import { MENU_ENTRY } from "../ActionMenu";
import { CopyPathEntries } from "../CopyPathEntries";
import { ContextMenu } from "../ContextMenu";
import { FOLDER_HINT, FolderHeading, MENU_HEADING, MENU_LINE } from "../folderMenuParts";

/** What the folder menu can do with the open folder (the buttons of the folder view). */
export type FolderCommand = "new" | "rename" | "move" | "import" | "series" | "remove" | "delete";

/**
 * The context menu of the open folder (right click on it in the tree or on the free space
 * of the folder view, spec: kontextmenue): the folder's actions of the folder view.
 */
export function FolderMenu({
  x,
  y,
  folder,
  isRoot,
  inCatalog,
  busy,
  onCommand,
  onClose,
}: {
  x: number;
  y: number;
  folder: string;
  /** a media root: it is neither renamed, moved, removed nor deleted */
  isRoot: boolean;
  /** catalog images directly in the folder */
  inCatalog: number;
  busy: boolean;
  onCommand: (command: FolderCommand) => void;
  onClose: () => void;
}) {
  const protectedFiles = useProtectedFiles();
  const entry = (command: FolderCommand, label: string, title?: string, disabled = false) => (
    <button
      type="button"
      data-closes
      disabled={busy || disabled}
      onClick={() => onCommand(command)}
      title={title}
      className={MENU_ENTRY}
    >
      {label}
    </button>
  );
  return (
    <ContextMenu x={x} y={y} label="Aktionen für den Ordner" onClose={onClose}>
      <FolderHeading folder={folder} />
      {entry("new", "+ Neuer Ordner …", FOLDER_HINT.new)}
      {!isRoot && entry("rename", "✎ Umbenennen …", FOLDER_HINT.rename)}
      {!isRoot && entry("move", "➜ Verschieben …", FOLDER_HINT.move)}
      {MENU_LINE}
      {entry("import", "In Katalog aufnehmen", "Die Bilder des Ordners in den Katalog aufnehmen (Unterordner wie in der Leiste eingestellt)")}
      {inCatalog > 0 && entry("series", "▤ Ordner als Serie", FOLDER_HINT.series)}
      {!isRoot && (
        <>
          {MENU_LINE}
          {entry("remove", "⊖ Aus Katalog entfernen …", FOLDER_HINT.remove)}
          {entry("delete", "🗑 Ordner löschen …", protectedFiles ? PROTECTED_HINT : FOLDER_HINT.delete, protectedFiles)}
        </>
      )}
    </ContextMenu>
  );
}

/** The context menu of the selected files of the folder view (spec: kontextmenue). */
export function FilesMenu({
  x,
  y,
  paths,
  total,
  busy,
  onOpen,
  onMove,
  onSelectAll,
  onClear,
  onClose,
}: {
  x: number;
  y: number;
  /** the selected files */
  paths: string[];
  /** files in the folder */
  total: number;
  busy: boolean;
  /** Show the one selected file in the lightbox (absent: several are selected). */
  onOpen?: () => void;
  onMove: () => void;
  onSelectAll: () => void;
  onClear: () => void;
  onClose: () => void;
}) {
  return (
    <ContextMenu x={x} y={y} label="Aktionen für die Auswahl" onClose={onClose}>
      <p className={MENU_HEADING}>{paths.length === 1 ? baseName(paths[0]) : `${formatCount(paths.length)} Bilder`}</p>
      {onOpen && (
        <button type="button" data-closes onClick={onOpen} className={MENU_ENTRY}>
          ⤢ Öffnen
        </button>
      )}
      <button
        type="button"
        data-closes
        disabled={busy}
        onClick={onMove}
        title="Die Bilder samt XMP- und Prompt-Dateien in einen anderen Ordner verschieben; der Katalog folgt"
        className={MENU_ENTRY}
      >
        ➜ Verschieben …
      </button>
      <CopyPathEntries paths={paths} count={paths.length} onDone={onClose} />
      {MENU_LINE}
      {paths.length < total && (
        <button type="button" data-closes onClick={onSelectAll} className={MENU_ENTRY}>
          Alle auswählen
        </button>
      )}
      <button type="button" data-closes onClick={onClear} className={MENU_ENTRY}>
        Auswahl aufheben
      </button>
    </ContextMenu>
  );
}
