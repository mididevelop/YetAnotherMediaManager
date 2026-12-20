import { formatCount } from "@yamm/ui";
import type { AlbumSort } from "../types";

interface Props {
  name: string;
  /** all images of the album (`null`: still loading) */
  images: number | null;
  /** the grid shows the order of the album (it can be changed) */
  ordered: boolean;
  busy: boolean;
  onBack: () => void;
  onSort: (by: AlbumSort) => void;
  /** Show the order of the album again. */
  onShowOrder: () => void;
}

/** Head of an opened album: its name and size, sorting it as a whole. */
export function AlbumBanner({ name, images, ordered, busy, onBack, onSort, onShowOrder }: Props) {
  return (
    <div
      className="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-fuchsia-900 bg-fuchsia-950/30 p-3 text-sm text-neutral-200"
      role="status"
      aria-label="Album"
    >
      <span className="min-w-0">
        <strong className="block truncate">▦ {name}</strong>
        <span className="text-xs text-neutral-400">
          {images !== null && `${formatCount(images)} ${images === 1 ? "Bild" : "Bilder"} im Album · `}
          {images === 0 ? (
            "Bilder im Katalog auswählen, dann „⋯ Mehr“ → „▦ Zu Album …“"
          ) : ordered ? (
            "Bilder ziehen ändert die Reihenfolge"
          ) : (
            <>
              anders sortiert als das Album ·{" "}
              <button type="button" onClick={onShowOrder} className="text-sky-400 hover:text-sky-300">
                Reihenfolge des Albums zeigen
              </button>
            </>
          )}
        </span>
      </span>
      <span className="ml-auto flex flex-wrap gap-2">
        <button
          type="button"
          onClick={onBack}
          className="rounded-md border border-fuchsia-800 px-2.5 py-1 text-xs text-fuchsia-100 hover:bg-fuchsia-900/50"
        >
          ← Zurück
        </button>
        <select
          value=""
          disabled={busy || !images}
          onChange={(e) => onSort(e.target.value as AlbumSort)}
          aria-label="Album sortieren"
          title="Die Reihenfolge des ganzen Albums neu festlegen; danach von Hand weiter ordnen"
          className="rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs text-neutral-200 disabled:opacity-50"
        >
          <option value="" disabled>
            Sortieren …
          </option>
          <option value="name">nach Ordner / Name</option>
          <option value="taken">nach Aufnahmedatum</option>
          <option value="reverse">umdrehen</option>
        </select>
      </span>
    </div>
  );
}
