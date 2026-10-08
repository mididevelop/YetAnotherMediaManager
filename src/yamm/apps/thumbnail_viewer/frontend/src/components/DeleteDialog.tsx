import { useEffect, useState } from "react";
import { catalogApi } from "../api";
import type { DeletePreview } from "../types";

export interface DeleteChoice {
  /** also move the originals of images that show their upscaled file */
  withOriginals: boolean;
}

interface Props {
  imageIds: number[];
  /** the chosen options, or `null` when cancelled */
  onClose: (choice: DeleteChoice | null) => void;
  describeFiles: (paths: string[]) => string;
}

const plural = (n: number, one: string, many: string) => `${n.toLocaleString("de-DE")} ${n === 1 ? one : many}`;

/**
 * Ask before deleting images: names exactly the files that would be moved into the
 * trash folder (asked from the server). For upscaled images "Original mit löschen"
 * (off by default) moves their original too.
 */
export function DeleteDialog({ imageIds, onClose, describeFiles }: Props) {
  const [withOriginals, setWithOriginals] = useState(false);
  const [preview, setPreview] = useState<DeletePreview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    catalogApi
      .deletePreview(imageIds, withOriginals)
      .then(setPreview)
      .catch((e: Error) => setError(e.message));
  }, [imageIds, withOriginals]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose(null);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={() => onClose(null)}
      role="dialog"
      aria-modal="true"
      aria-label="Bilder löschen"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex w-full max-w-lg flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">{plural(imageIds.length, "Bild", "Bilder")} löschen?</h2>
        {error && <p className="text-red-300">{error}</p>}
        {!preview && !error && <p className="text-neutral-500">Prüft die Dateien …</p>}
        {preview && (
          <>
            <p>
              In den Papierkorb-Ordner verschoben werden: <strong>{describeFiles(preview.files)}</strong>.
            </p>
            {preview.missing.length > 0 && (
              <p className="text-amber-200">
                {preview.missing.length === 1
                  ? "1 Bild fehlt bereits – von ihm werden nur die Begleitdateien verschoben."
                  : `${preview.missing.length} Bilder fehlen bereits – von ihnen werden nur die Begleitdateien verschoben.`}
              </p>
            )}
            {preview.originals > 0 && (
              <label className="flex items-start gap-2 rounded-lg border border-violet-900 bg-violet-950/30 p-2">
                <input
                  type="checkbox"
                  checked={withOriginals}
                  onChange={(e) => setWithOriginals(e.target.checked)}
                  className="mt-0.5"
                />
                <span>
                  Original mit löschen
                  <span className="block text-xs text-neutral-400">
                    {plural(preview.originals, "Bild ist", "Bilder sind")} hochskaliert. Ohne Haken bleibt das Original
                    mit seiner Prompt-Datei im Ordner liegen (ein Ordner-Import nimmt es wieder auf).
                  </span>
                </span>
              </label>
            )}
            <p className="text-neutral-400">Die Bilder werden aus dem Katalog entfernt.</p>
          </>
        )}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={() => onClose(null)}
            className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800"
          >
            Abbrechen
          </button>
          <button
            type="button"
            autoFocus
            disabled={!preview}
            onClick={() => onClose({ withOriginals })}
            className="rounded-lg bg-red-600 px-3 py-1.5 font-medium text-white hover:bg-red-500 disabled:bg-neutral-800 disabled:text-neutral-500"
          >
            Löschen
          </button>
        </div>
      </div>
    </div>
  );
}
