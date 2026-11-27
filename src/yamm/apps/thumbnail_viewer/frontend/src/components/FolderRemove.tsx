import { useEffect, useState } from "react";
import { useFolderRemove } from "../hooks/useFolderActions";

interface Props {
  /** the folder whose catalog images (sub-folders included) leave the catalog */
  folder: string;
  /** the images left the catalog: reload it */
  onRemoved: (folder: string) => void;
  disabled?: boolean;
  className?: string;
}

/** "⊖ Aus Katalog entfernen …" as a button with its outcome (see `useFolderRemove`). */
export function FolderRemove({ folder, onRemoved, disabled, className = "" }: Props) {
  const removal = useFolderRemove(onRemoved);
  const [note, setNote] = useState<{ text: string; failed: boolean } | null>(null);

  useEffect(() => setNote(null), [folder]);

  return (
    <span className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-neutral-400 ${className}`}>
      <button
        type="button"
        onClick={() => void removal.ask(folder).then((outcome) => outcome && setNote(outcome))}
        disabled={disabled || removal.busy}
        title="Die Katalogbilder des Ordners samt Unterordnern aus dem Katalog entfernen; die Dateien bleiben"
        className="rounded-md border border-amber-800 px-2 py-1 text-amber-200 hover:bg-amber-900/40 disabled:opacity-50"
      >
        ⊖ Aus Katalog entfernen …
      </button>
      {note && (
        <span role="status" className={note.failed ? "text-red-300" : ""}>
          {note.text}
        </span>
      )}
    </span>
  );
}
