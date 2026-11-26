import { useEffect, useState } from "react";
import { seriesApi } from "../api";
import { confirmDialog } from "./Dialogs";

interface Props {
  /** the folder whose catalog images become a series */
  folder: string;
  /** series were made: reload the images */
  onMade: () => void;
  disabled?: boolean;
  className?: string;
}

const button = "rounded-md border border-neutral-700 px-2 py-1 text-neutral-200 hover:bg-neutral-800 disabled:opacity-50";

/**
 * "Ordner als Serie": the catalog images of a folder become one series named after the
 * folder, ordered by file name; with "je Unterordner" every sub-folder becomes its own.
 */
export function FolderSeries({ folder, onMade, disabled, className = "" }: Props) {
  const [subfolders, setSubfolders] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => setNote(null), [folder]);

  async function make() {
    const name = folder.split("/").filter(Boolean).pop() ?? folder;
    const ok = await confirmDialog(
      subfolders
        ? `Die Katalogbilder von ${folder} und jedem Unterordner jeweils als Serie zusammenfassen (benannt nach dem Ordner)? Sie verlassen ihre bisherigen Serien; die Reihenfolge folgt dem Dateinamen.`
        : `Die Katalogbilder von ${folder} als Serie „${name}“ zusammenfassen? Sie verlassen ihre bisherigen Serien; die Reihenfolge folgt dem Dateinamen.`,
    );
    if (!ok) return;
    try {
      const { count } = await seriesApi.fromFolder(folder, subfolders);
      setNote(count === 0 ? "Keine Serie angelegt (weniger als zwei Katalogbilder)." : `${count} Serie(n) angelegt.`);
      onMade();
    } catch (err) {
      setNote(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <span className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-neutral-400 ${className}`}>
      <button
        type="button"
        onClick={() => void make()}
        disabled={disabled}
        title="Die Katalogbilder des Ordners zu einer Serie mit dem Ordnernamen zusammenfassen"
        className={button}
      >
        Ordner als Serie
      </button>
      <label className="flex items-center gap-1.5">
        <input type="checkbox" checked={subfolders} onChange={(e) => setSubfolders(e.target.checked)} />
        je Unterordner eine Serie
      </label>
      {note && <span role="status">{note}</span>}
    </span>
  );
}
