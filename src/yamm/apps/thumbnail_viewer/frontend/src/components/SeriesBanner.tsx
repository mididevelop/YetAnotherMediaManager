import { useEffect, useState } from "react";
import { catalogThumbnailUrl, searchApi } from "../api";
import { SERIES_KINDS } from "../series";
import type { SeriesInfo } from "../types";

interface Props {
  series: SeriesInfo;
  busy: boolean;
  onBack: () => void;
  onRename: () => void;
  onDissolve: () => void;
  /** Select these images (the ones that do not fit the series). */
  onSelect: (ids: number[]) => void;
}

/** Head of an opened series: its cover, name and the series actions. */
export function SeriesBanner({ series, busy, onBack, onRename, onDissolve, onSelect }: Props) {
  const [checking, setChecking] = useState(false);
  const [outcome, setOutcome] = useState<string | null>(null);

  // the result belongs to one series
  useEffect(() => setOutcome(null), [series.id]);

  async function checkOutliers() {
    setChecking(true);
    try {
      const found = await searchApi.seriesOutliers(series.id);
      if (found.analysed < 4) {
        setOutcome(`Zu wenige analysierte Bilder (${found.analysed} von ${found.images}); mindestens 4 nötig.`);
      } else if (found.outliers.length === 0) {
        setOutcome("Alle Bilder passen zur Serie.");
      } else {
        onSelect(found.outliers.map((o) => o.id));
        setOutcome(`${found.outliers.length} Bild(er) passen vermutlich nicht zur Serie – ausgewählt, „Aus Serie lösen“ in der Auswahlleiste.`);
      }
    } catch (e) {
      setOutcome((e as Error).message);
    } finally {
      setChecking(false);
    }
  }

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
          disabled={busy || checking}
          onClick={() => void checkOutliers()}
          title="Bilder finden, die nach ihrem Inhalt nicht zur Serie passen (braucht die Inhaltsanalyse)"
          className="rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-200 hover:bg-neutral-800 disabled:opacity-50"
        >
          Ausreißer suchen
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
      {outcome && <p className="basis-full text-xs text-teal-100/80">{outcome}</p>}
    </div>
  );
}
