import { catalogThumbnailUrl } from "../api";
import { SERIES_KINDS } from "../series";
import type { SeriesInfo } from "../types";

interface Props {
  series: SeriesInfo;
  busy: boolean;
  onBack: () => void;
  onRename: () => void;
  onDissolve: () => void;
}

/** Head of an opened series: its cover, name and the series actions. */
export function SeriesBanner({ series, busy, onBack, onRename, onDissolve }: Props) {
  return (
    <div
      className="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-teal-900 bg-teal-950/30 p-3 text-sm text-neutral-200"
      role="status"
      aria-label="Serie"
    >
      {series.cover_id !== null && (
        <img src={catalogThumbnailUrl(series.cover_id)} alt="" className="size-14 shrink-0 rounded bg-neutral-800 object-cover" />
      )}
      <span className="min-w-0">
        <strong className="block truncate">{series.name}</strong>
        <span className="text-xs text-neutral-400">
          {SERIES_KINDS[series.kind]} · {series.size} Bilder in Reihenfolge der Serie · Bilder ziehen ändert die Reihenfolge · ★ markiert das Titelbild
        </span>
      </span>
      <span className="ml-auto flex flex-wrap gap-2">
        <button
          type="button"
          onClick={onBack}
          className="rounded-md border border-teal-800 px-2.5 py-1 text-xs text-teal-100 hover:bg-teal-900/50"
        >
          ← Zurück
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onRename}
          className="rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-200 hover:bg-neutral-800 disabled:opacity-50"
        >
          ✎ Umbenennen
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onDissolve}
          title="Die Serie auflösen; die Bilder bleiben im Katalog"
          className="rounded-md border border-red-900 px-2.5 py-1 text-xs text-red-200 hover:bg-red-950/50 disabled:opacity-50"
        >
          Serie auflösen
        </button>
      </span>
    </div>
  );
}
