import { useEffect, useState } from "react";
import { useFolderSeries } from "../hooks/useFolderActions";
import { useRequest } from "../hooks/useRequest";

interface Props {
  /** the folder whose catalog images become a series */
  folder: string;
  /** series were made: reload the images */
  onMade: () => void;
  disabled?: boolean;
  className?: string;
  /** Make the series as if the button was pressed whenever this changes (context menu; 0: never). */
  request?: number;
}

const button = "rounded-md border border-neutral-700 px-2 py-1 text-neutral-200 hover:bg-neutral-800 disabled:opacity-50";

/** "Ordner als Serie" as a button with its "je Unterordner" box (see `useFolderSeries`). */
export function FolderSeries({ folder, onMade, disabled, className = "", request = 0 }: Props) {
  const make = useFolderSeries(onMade);
  const [subfolders, setSubfolders] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => setNote(null), [folder]);
  const run = () => void make(folder, subfolders).then((text) => text && setNote(text));
  useRequest(request, run);

  return (
    <span className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-neutral-400 ${className}`}>
      <button
        type="button"
        onClick={run}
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
