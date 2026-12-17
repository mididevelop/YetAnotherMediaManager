import { PROTECTED_HINT, useProtectedFiles } from "../../catalog";
import { MENU_ENTRY } from "../ActionMenu";
import { ContextMenu } from "../ContextMenu";

/** What the folder menu can do with the open folder (the buttons of the folder view). */
export type FolderCommand = "new" | "rename" | "move" | "import" | "series" | "remove" | "delete";

const HEADING = "truncate px-3 py-1 text-xs text-neutral-400";
const LINE = <hr className="my-1 border-neutral-800" />;

const baseName = (path: string) => path.split("/").filter(Boolean).pop() ?? path;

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
      <p className={HEADING} title={folder}>
        📁 {baseName(folder)}
      </p>
      {entry("new", "+ Neuer Ordner …", "Einen Unterordner anlegen")}
      {!isRoot && entry("rename", "✎ Umbenennen …", "Die Katalogbilder darin behalten Tags, Bewertungen und Prompts")}
      {!isRoot && entry("move", "➜ Verschieben …", "Ordner mit allem darin verschieben")}
      {LINE}
      {entry("import", "In Katalog aufnehmen", "Die Bilder des Ordners in den Katalog aufnehmen (Unterordner wie in der Leiste eingestellt)")}
      {inCatalog > 0 && entry("series", "▤ Ordner als Serie", "Die Katalogbilder des Ordners zu einer Serie mit dem Ordnernamen zusammenfassen")}
      {!isRoot && (
        <>
          {LINE}
          {entry(
            "remove",
            "⊖ Aus Katalog entfernen …",
            "Die Katalogbilder des Ordners samt Unterordnern aus dem Katalog entfernen; die Dateien bleiben",
          )}
          {entry(
            "delete",
            "🗑 Ordner löschen …",
            protectedFiles ? PROTECTED_HINT : "Den Ordner samt Unterordnern und allen Dateien in den Papierkorb-Ordner verschieben",
            protectedFiles,
          )}
        </>
      )}
    </ContextMenu>
  );
}

/** The context menu of the selected files of the folder view (spec: kontextmenue). */
export function FilesMenu({
  x,
  y,
  names,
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
  /** names of the selected files */
  names: string[];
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
      <p className={HEADING}>{names.length === 1 ? names[0] : `${names.length.toLocaleString("de-DE")} Bilder`}</p>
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
      {LINE}
      {names.length < total && (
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
