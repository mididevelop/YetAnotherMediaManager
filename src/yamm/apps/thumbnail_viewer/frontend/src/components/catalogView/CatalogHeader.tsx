import { formatBytes, formatCount } from "@yamm/ui";
import { type ReactNode, useEffect, useRef, useState } from "react";
import type { FilesSize } from "../../hooks/useCatalogPages";
import type { Filters } from "../../types";
import { ViewControls } from "../filterBar/ViewControls";
import { FolderActions } from "../FolderActions";

interface Props {
  /** images matching the filter (`null`: still loading) */
  total: number | null;
  /** images in the catalog (`null`: unknown) */
  catalogTotal: number | null;
  /** size of all files matching the filter (`null`: unknown) */
  filesSize: FilesSize | null;
  /** the tile size slider */
  tileSlider?: ReactNode;
  /** images loaded so far */
  loaded: number;
  /** the filter: series stacked or not and the sort order are chosen here */
  filters: Filters;
  onFiltersChange: (patch: Partial<Filters>) => void;
  /** the shown folder without the filter: how many of its images the filter hides */
  folderAll: { filters: Filters; total: number } | null;
  onShowFilters: (filters: Filters) => void;
  /** the filter shows only rejected images (never in a slideshow) */
  rejectedOnly: boolean;
  /** a slideshow can be started (the catalog is known, none is starting) */
  slideshowReady: boolean;
  /** start a slideshow of the filter (`dialog`: settings first) */
  onSlideshow: (dialog: boolean) => void;
  /** make a video of that slideshow (absent: no `video` extra) */
  onVideo?: () => void;
  /** the filtered folder, for its "📁 Ordner" menu (`null`: none) */
  folder: string | null;
  onSeriesMade: () => void;
  onFolderDeleted: (folder: string, gone: boolean) => void;
  onFolderRemoved: (folder: string) => void;
  onFolderNote: (text: string, failed: boolean) => void;
}

/** How to select and the keys of the grid (like Darktable's). */
const KEYS: [string, string][] = [
  ["Strg/Shift+Klick oder ☐", "Bilder auswählen (zum Taggen und Bearbeiten)"],
  ["Pfeiltasten", "Cursor bewegen (Shift: Auswahl erweitern)"],
  ["Leertaste", "Bild unter dem Cursor auswählen"],
  ["Strg+A", "alle auswählen"],
  ["Enter", "Vollbild"],
  ["Esc", "Auswahl aufheben"],
  ["0–5", "Sterne (Auswahl oder Bild unter dem Cursor)"],
  ["R", "ablehnen"],
  ["F1–F5", "Farblabels"],
  ["Strg+Z", "letzte Änderung zurücknehmen"],
];

/** ⌨: the keys of the grid in a small panel, instead of a hint always shown. */
function KeysButton() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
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
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-label="Tastenkürzel"
        title="Auswählen und Tastenkürzel (wie in Darktable)"
        className="rounded-md border border-neutral-700 px-2 py-1 text-xs text-neutral-200 hover:bg-neutral-800"
      >
        ⌨
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-1 w-96 max-w-[calc(100vw-1.5rem)] rounded-lg border border-neutral-700 bg-neutral-900 p-3 text-xs shadow-xl">
          <table>
            <tbody>
              {KEYS.map(([key, what]) => (
                <tr key={key}>
                  <td className="py-0.5 pr-3 font-mono whitespace-nowrap text-neutral-200">{key}</td>
                  <td className="py-0.5 text-neutral-400">{what}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/**
 * The line above the grid: number of images (of the catalog's), what the filter hides,
 * series stacked or not, sort order, slideshow, folder menu and the keys.
 */
export function CatalogHeader({
  total,
  catalogTotal,
  filesSize,
  tileSlider,
  loaded,
  filters,
  onFiltersChange,
  folderAll,
  onShowFilters,
  rejectedOnly,
  slideshowReady,
  onSlideshow,
  onVideo,
  folder,
  onSeriesMade,
  onFolderDeleted,
  onFolderRemoved,
  onFolderNote,
}: Props) {
  return (
    <div className="mb-3 flex flex-wrap items-start gap-3">
      <p
        className="min-w-0 text-sm text-neutral-400"
        title={total !== null && loaded < total ? `${formatCount(loaded)} davon geladen` : undefined}
      >
        {total === null ? "lädt …" : `${formatCount(total)} Bilder`}
        {total !== null && catalogTotal !== null && total < catalogTotal && (
          <span className="text-neutral-500"> von {formatCount(catalogTotal)}</span>
        )}
        {total !== null && folderAll && folderAll.total > total && (
          <span className="text-amber-300/90">
            {" "}
            · {formatCount(folderAll.total - total)} von {formatCount(folderAll.total)} im Ordner
            durch den Filter ausgeblendet{" "}
            <button
              type="button"
              onClick={() => onShowFilters(folderAll.filters)}
              className="text-sky-400 hover:text-sky-300"
              title="Alle Bilder dieses Ordners zeigen: jede Bewertung, auch abgelehnte und fehlende; die übrigen Filter zurückgesetzt"
            >
              alle zeigen
            </button>
          </span>
        )}
      </p>
      {total !== null && total > 0 && filesSize && (
        <span
          role="note"
          aria-label="Gesamtgröße"
          className="text-sm text-neutral-500"
          title={
            "Größe aller Dateien, die der Filter zeigt (gestapelte Serien: nur das gezeigte Bild)" +
            (filesSize.unsized ? ` · ${formatCount(filesSize.unsized)} noch nicht gemessen` : "")
          }
        >
          {filesSize.unsized > 0 && "mind. "}
          {formatBytes(filesSize.bytes)}
        </span>
      )}
      <div className="ml-auto flex flex-wrap items-start gap-2">
        <span className="self-center">{tileSlider}</span>
        <ViewControls filters={filters} onChange={onFiltersChange} order={false} />
        <button
          type="button"
          disabled={!total || rejectedOnly || !slideshowReady}
          onClick={(e) => onSlideshow(e.shiftKey)}
          title={
            rejectedOnly
              ? "Der Filter zeigt nur abgelehnte Bilder – die laufen nie in einer Diashow"
              : "Diashow über alle Bilder des Filters (ohne abgelehnte), auch wenn Bilder ausgewählt sind · Shift+Klick: Einstellungen"
          }
          className="rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-200 hover:bg-neutral-800 disabled:opacity-50"
        >
          ▶ Diashow
        </button>
        {onVideo && (
          <button
            type="button"
            disabled={!total || rejectedOnly || !slideshowReady}
            onClick={onVideo}
            aria-label="Video aus allen Bildern des Filters"
            title="Diashow als Video (MP4) aus allen Bildern des Filters (ohne abgelehnte, höchstens 10.000)"
            className="rounded-md border border-neutral-700 px-2 py-1 text-xs text-neutral-200 hover:bg-neutral-800 disabled:opacity-50"
          >
            🎞
          </button>
        )}
        {folder && (
          <FolderActions
            folder={folder}
            onSeriesMade={onSeriesMade}
            onFolderDeleted={onFolderDeleted}
            onFolderRemoved={onFolderRemoved}
            onNote={onFolderNote}
          />
        )}
        <KeysButton />
      </div>
    </div>
  );
}
