import { baseName } from "../paths";

/** The heading line of a context menu. */
export const MENU_HEADING = "truncate px-3 py-1 text-xs text-neutral-400";
export const MENU_LINE = <hr className="my-1 border-neutral-800" />;

/** The folder a menu acts on: its name, the full path as tooltip. */
export function FolderHeading({ folder }: { folder: string }) {
  return (
    <p className={MENU_HEADING} title={folder}>
      📁 {baseName(folder)}
    </p>
  );
}

/** Tooltips of the folder actions, the same in every folder menu. */
export const FOLDER_HINT = {
  new: "Einen Unterordner anlegen",
  rename: "Die Katalogbilder darin behalten Tags, Bewertungen und Prompts",
  move: "Ordner mit allem darin verschieben",
  series: "Katalogbilder zu einer Serie mit dem Ordnernamen, nach Dateiname",
  subfolderSeries: "Der Ordner und jeder Unterordner werden je eine Serie",
  remove: "Die Katalogbilder des Ordners samt Unterordnern aus dem Katalog entfernen; die Dateien bleiben",
  delete: "Den Ordner samt Unterordnern und allen Dateien in den Papierkorb-Ordner verschieben",
} as const;

/**
 * The variant entry of a folder menu: `marked` is the variant folder the folder lies in
 * (itself or one above), `null` when none.
 */
export function variantEntry(marked: string | null, folder: string): { label: string; hint: string } {
  if (!marked) {
    return {
      label: "≠ Keine Duplikate untereinander",
      hint: "Der Duplikat-Scan meldet Bilder hier und darunter nicht untereinander, nur Kopien anderswo",
    };
  }
  return {
    label: "≠ Varianten-Ordner aufheben",
    hint:
      marked === folder
        ? "Der Duplikat-Scan vergleicht die Bilder wieder untereinander"
        : `Markiert ist ${baseName(marked)} (gilt auch für diesen Ordner)`,
  };
}
