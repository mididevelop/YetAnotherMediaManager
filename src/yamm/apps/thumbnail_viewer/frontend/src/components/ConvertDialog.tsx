import { useCallback, useEffect, useMemo, useState } from "react";
import { filesApi } from "../api";
import { useJob } from "../hooks/useJob";
import type { CatalogImage, CatalogJob } from "../types";

interface Props {
  /** the selected PSD images */
  images: CatalogImage[];
  /** the job finished: these images show their JPEG now */
  onConverted: (ids: number[]) => void;
  onClose: () => void;
}

const plural = (n: number, one: string, many: string) => `${n.toLocaleString("de-DE")} ${n === 1 ? one : many}`;

/**
 * Convert PSD images into JPEG files next to them (a catalog job). The catalog images
 * keep tags, rating and texts and show the JPEG afterwards; the PSD stays unless
 * "PSD in den Papierkorb" is ticked.
 */
export function ConvertDialog({ images, onConverted, onClose }: Props) {
  const [trash, setTrash] = useState(false);
  const [started, setStarted] = useState(false);
  const ids = useMemo(() => images.map((img) => img.id), [images]);
  const onDone = useCallback(
    (job: CatalogJob) => {
      if (job.status === "done") onConverted(ids);
    },
    [onConverted, ids],
  );
  const convert = useJob("psd-convert", onDone);
  const job = started ? convert.job : null;
  const result = job?.status === "done" ? job.result : null;
  const failed = result && typeof result.failed === "object" ? Object.entries(result.failed as unknown as Record<string, string>) : [];

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  function start() {
    setStarted(true);
    convert.start(() => filesApi.convert(ids, trash));
  }

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="PSD in JPEG umwandeln"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex w-full max-w-lg flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">{plural(images.length, "PSD-Datei", "PSD-Dateien")} in JPEG umwandeln</h2>
        <p className="text-neutral-300">
          Das zusammengefügte Bild jeder PSD-Datei wird als <code>name.jpeg</code> daneben gespeichert (Transparenz wird weiß).
          Die Katalogbilder zeigen danach die JPEG-Datei und behalten Tags, Bewertung, Texte und Prompt.
        </p>
        <label className="flex items-start gap-2 rounded-lg border border-neutral-800 p-2">
          <input type="checkbox" checked={trash} disabled={started} onChange={(e) => setTrash(e.target.checked)} className="mt-0.5" />
          <span>
            PSD in den Papierkorb
            <span className="block text-xs text-neutral-400">
              Ohne Haken bleibt die PSD-Datei im Ordner liegen; die Ordnerüberwachung nimmt sie nicht wieder auf.
            </span>
          </span>
        </label>
        <p role="status" className="text-xs">
          {job?.status === "queued" && <span className="text-amber-300/80">Wartet, bis die laufende Aufgabe fertig ist …</span>}
          {job?.status === "running" && (
            <span className="text-sky-300">
              Wandle um … {Number(job.progress?.done ?? 0)}/{Number(job.progress?.total ?? images.length)}
            </span>
          )}
          {result && (
            <span className="text-emerald-300">
              {plural(Number(result.converted), "Datei", "Dateien")} umgewandelt
              {Number(result.trashed) > 0 && ` · ${plural(Number(result.trashed), "PSD", "PSDs")} im Papierkorb`}
            </span>
          )}
          {convert.error && <span className="text-red-300">{convert.error}</span>}
        </p>
        {failed.length > 0 && (
          <ul className="max-h-32 overflow-y-auto text-xs text-red-300">
            {failed.map(([path, reason]) => (
              <li key={path}>
                {path}: {reason}
              </li>
            ))}
          </ul>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            {started ? "Schließen" : "Abbrechen"}
          </button>
          {!started && (
            <button
              type="button"
              autoFocus
              onClick={start}
              className="rounded-lg bg-sky-700 px-3 py-1.5 font-medium text-white hover:bg-sky-600"
            >
              Umwandeln
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
