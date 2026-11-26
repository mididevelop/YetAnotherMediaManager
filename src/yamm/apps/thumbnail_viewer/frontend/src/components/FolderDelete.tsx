import { PROTECTED_HINT, useProtectedFiles } from "../catalog";
import { useFolderDelete } from "../hooks/useFolderActions";
import type { CatalogJob } from "../types";

interface Props {
  /** the folder to delete with everything in it (`null`: only the outcome of the last deletion shows) */
  folder: string | null;
  /** the job finished (`status` "done": the folder is gone): reload the catalog */
  onDeleted: (job: CatalogJob) => void;
  disabled?: boolean;
  className?: string;
}

/** "🗑 Ordner löschen …" as a button with its status (see `useFolderDelete`). */
export function FolderDelete({ folder, onDeleted, disabled, className = "" }: Props) {
  const protectedFiles = useProtectedFiles();
  const deletion = useFolderDelete(onDeleted);
  const status = deletion.progress ?? deletion.error ?? deletion.outcome;
  if (!folder && !status) return null;
  return (
    <span className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-neutral-400 ${className}`}>
      {folder && (
        <button
          type="button"
          onClick={() => void deletion.ask(folder)}
          disabled={disabled || deletion.busy || protectedFiles}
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
      {status && (
        <span role="status" className={deletion.error && !deletion.progress ? "text-red-300" : deletion.progress ? "text-sky-300" : ""}>
          {status}
        </span>
      )}
    </span>
  );
}
