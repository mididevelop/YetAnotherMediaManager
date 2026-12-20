import { useEffect, useState } from "react";
import { artistsApi, catalogThumbnailUrl } from "../api";
import type { Artist } from "../types";

/** The images of an artist to choose its cover from (best rated and newest first). */
export function CoverDialog({
  artist,
  onClose,
  onChoose,
}: {
  artist: Artist;
  onClose: () => void;
  onChoose: (imageId: number) => Promise<void>;
}) {
  const [ids, setIds] = useState<number[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    artistsApi
      .covers(artist.tag_id)
      .then(setIds)
      .catch((e: Error) => setError(e.message));
  }, [artist.tag_id]);

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      onKeyDown={(e) => e.key === "Escape" && onClose()}
      role="dialog"
      aria-modal="true"
      aria-label={`Titelbild von ${artist.label} wählen`}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-4xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Titelbild von „{artist.label}“ wählen</h2>
        <p className="text-xs text-neutral-400">Bestbewertete und neueste zuerst; verworfene Bilder können kein Titelbild sein.</p>
        {error && <p className="text-red-300">{error}</p>}
        {ids === null && !error && <p className="text-neutral-500">Lädt …</p>}
        {ids !== null && (
          <ul className="grid min-h-0 grid-cols-[repeat(auto-fill,minmax(7.5rem,1fr))] gap-2 overflow-y-auto">
            {ids.map((id) => (
              <li key={id}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    setBusy(true);
                    await onChoose(id);
                    setBusy(false);
                  }}
                  className={`block w-full overflow-hidden rounded-md border ${
                    id === artist.cover_id ? "border-amber-400 ring-2 ring-amber-400/60" : "border-neutral-800 hover:border-sky-600"
                  }`}
                >
                  <img src={catalogThumbnailUrl(id)} alt="" loading="lazy" className="aspect-[4/5] w-full bg-neutral-800 object-cover" />
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex justify-end">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Schließen
          </button>
        </div>
      </div>
    </div>
  );
}
