import { useCallback, useEffect, useRef, useState } from "react";
import { PROTECTED_HINT, useProtectedFiles, useVariantFolder } from "../catalog";
import { folderDeleteOutcome, useFolderDelete, useFolderRemove, useFolderSeries } from "../hooks/useFolderActions";
import type { CatalogJob } from "../types";

interface Props {
  /** the catalog folder the filter shows */
  folder: string;
  /** series were made of the folder: reload the images */
  onSeriesMade: () => void;
  /** a deletion of the folder finished (`gone`: it worked) */
  onFolderDeleted: (folder: string, gone: boolean) => void;
  /** the folder's catalog images left the catalog (files untouched) */
  onFolderRemoved: (folder: string) => void;
  /** the outcome of an action, shown by the catalog (it outlives the folder filter) */
  onNote: (note: string, failed: boolean) => void;
}

const baseName = (path: string) => path.split("/").filter(Boolean).pop() ?? path;
const entry =
  "flex w-full flex-col items-start gap-0.5 rounded-md px-3 py-2 text-left hover:bg-neutral-800 disabled:opacity-50 disabled:hover:bg-transparent";

/**
 * The "📁 Ordner ▾" menu of the catalog page for the folder its filter shows: make a
 * series of it ("Ordner als Serie", optionally one per sub-folder), remove its catalog
 * images from the catalog (files stay) or delete it with everything in it. While a deletion runs the button shows its progress.
 */
export function FolderActions({ folder, onSeriesMade, onFolderDeleted, onFolderRemoved, onNote }: Props) {
  const protectedFiles = useProtectedFiles();
  const [open, setOpen] = useState(false);
  const [subfolders, setSubfolders] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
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
  const variants = useVariantFolder(folder);

  useEffect(() => {
    if (!open) return;
    function onDown(event: MouseEvent) {
      if (ref.current && !ref.current.contains(event.target as Node)) setOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  async function series() {
    setOpen(false);
    const note = await makeSeries(folder, subfolders);
    if (note) onNote(note, false);
  }

  async function uncatalog() {
    setOpen(false);
    const note = await removal.ask(folder);
    if (note) onNote(note.text, note.failed);
  }

  function remove() {
    setOpen(false);
    void deletion.ask(folder);
  }

  useEffect(() => {
    if (deletion.error) onNote(deletion.error, true);
  }, [deletion.error, onNote]);

  return (
    <div ref={ref} className="relative ml-auto shrink-0 text-xs">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-haspopup="menu"
        title={`Aktionen für den Ordner ${folder}`}
        className="rounded-md border border-neutral-700 px-2.5 py-1 text-neutral-200 hover:bg-neutral-800"
      >
        {deletion.progress ?? `📁 ${baseName(folder)} ▾`}
      </button>
      <div
        role="menu"
        aria-label="Ordner-Aktionen"
        className={`absolute right-0 z-40 mt-1 w-72 max-w-[calc(100vw-1.5rem)] flex-col gap-1 rounded-lg border border-neutral-700 bg-neutral-900 p-1.5 shadow-xl ${open ? "flex" : "hidden"}`}
      >
        <p className="truncate px-3 pt-1 text-neutral-500" title={folder}>
          {folder}
        </p>
        <button type="button" role="menuitem" onClick={() => void series()} className={entry}>
          <span className="text-sm text-neutral-100">▤ Ordner als Serie</span>
          <span className="text-neutral-400">Katalogbilder zu einer Serie mit dem Ordnernamen, nach Dateiname</span>
        </button>
        <label className="flex items-center gap-1.5 px-3 pb-1 text-neutral-300">
          <input type="checkbox" checked={subfolders} onChange={(e) => setSubfolders(e.target.checked)} />
          je Unterordner eine Serie
        </label>
        {variants.set && (
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              variants.set?.(variants.entry ?? folder, !variants.entry);
            }}
            className={entry}
          >
            <span className="text-sm text-teal-200">
              {variants.entry ? "≠ Varianten-Ordner aufheben" : "≠ Keine Duplikate untereinander"}
            </span>
            <span className="text-neutral-400">
              {variants.entry
                ? variants.entry === folder
                  ? "Der Duplikat-Scan vergleicht die Bilder wieder untereinander"
                  : `Markiert ist ${baseName(variants.entry)} (gilt auch für diesen Ordner)`
                : "Der Duplikat-Scan meldet Bilder hier und darunter nicht untereinander, nur Kopien anderswo"}
            </span>
          </button>
        )}
        <hr className="my-1 border-neutral-800" />
        <button
          type="button"
          role="menuitem"
          onClick={() => void uncatalog()}
          disabled={removal.busy || deletion.busy}
          className={entry}
        >
          <span className="text-sm text-amber-200">⊖ Ordner aus Katalog entfernen …</span>
          <span className="text-neutral-400">Katalogbilder samt Unterordnern entfernen, Dateien bleiben</span>
        </button>
        <button
          type="button"
          role="menuitem"
          onClick={remove}
          disabled={deletion.busy || protectedFiles}
          title={protectedFiles ? PROTECTED_HINT : undefined}
          className={entry}
        >
          <span className="text-sm text-red-200">🗑 Ordner löschen …</span>
          <span className="text-neutral-400">samt Unterordnern und allen Dateien in den Papierkorb-Ordner</span>
        </button>
      </div>
    </div>
  );
}
