import type { Filters } from "../../types";
import { FolderActions } from "../FolderActions";

interface Props {
  /** images matching the filter (`null`: still loading) */
  total: number | null;
  /** images loaded so far */
  loaded: number;
  /** the shown folder without the filter: how many of its images the filter hides */
  folderAll: { filters: Filters; total: number } | null;
  onShowFilters: (filters: Filters) => void;
  /** show the hint on selecting and the keys (nothing selected yet) */
  hint: boolean;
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

/** The line above the grid: number of images, what the filter hides, slideshow and folder menu. */
export function CatalogHeader({
  total,
  loaded,
  folderAll,
  onShowFilters,
  hint,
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
    <div className="mb-3 flex items-start gap-3">
      <p className="min-w-0 text-sm text-neutral-400">
        {total === null ? "lädt …" : `${total.toLocaleString("de-DE")} Bilder`}
        {total !== null && loaded < total && ` · ${loaded} geladen`}
        {total !== null && folderAll && folderAll.total > total && (
          <span className="text-amber-300/90">
            {" "}
            · {(folderAll.total - total).toLocaleString("de-DE")} von {folderAll.total.toLocaleString("de-DE")} im Ordner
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
        {hint && (
          <span
            className="hidden text-neutral-600 md:inline"
            title={
              "Pfeiltasten: Cursor (Shift: Auswahl erweitern) · Leertaste: auswählen · Strg+A: alle\n" +
              "Enter: Vollbild · Esc: Auswahl aufheben · 0–5 / R / F1–F5: Auswahl oder Bild unter dem Cursor"
            }
          >
            {" "}
            · Strg/Shift+Klick oder ☐ wählt Bilder zum Taggen aus · ⌨ Tasten wie in Darktable
          </span>
        )}
      </p>
      <div className="ml-auto flex shrink-0 items-start gap-2">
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
      </div>
    </div>
  );
}
