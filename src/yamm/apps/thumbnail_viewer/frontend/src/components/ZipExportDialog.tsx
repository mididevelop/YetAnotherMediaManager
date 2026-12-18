import { useEffect, useRef, useState } from "react";
import { exchangeApi, jobsApi } from "../api";
import { useJob } from "../hooks/useJob";
import type { CatalogJob, ExportTarget } from "../types";

const fmt = (v: unknown) => Number(v ?? 0).toLocaleString("de-DE");
const megabytes = (v: unknown) => `${(Number(v ?? 0) / 2 ** 20).toLocaleString("de-DE", { maximumFractionDigits: 1 })} MB`;

interface Props {
  /** the selected images, or all images of a filter */
  target: ExportTarget;
  /** how many of the loaded selected images show their upscaled file (unknown for a filter) */
  upscaled?: number;
  onClose: () => void;
}

/** "Die 3 Bilder kommen" for a selection, all images of the filter otherwise. */
function scopeText(target: ExportTarget): string {
  if (!("image_ids" in target) || !target.image_ids) return "Alle Bilder des aktuellen Filters kommen";
  const n = target.image_ids.length;
  return n === 1 ? "Das Bild kommt" : `Die ${fmt(n)} Bilder kommen`;
}

/** Hand the browser the zip of a finished export as a download. */
function download(job: CatalogJob) {
  const name = typeof job.result?.archive === "string" ? job.result.archive : "yamm-export.zip";
  const link = Object.assign(document.createElement("a"), { href: exchangeApi.exportFileUrl(job.id), download: name });
  link.click();
}

/**
 * Pack the selected images with their sidecars (XMP, prompt JSON) and catalog data into a
 * zip for another YAMM installation (`specs/austausch.md`); the zip is downloaded when ready.
 */
export function ZipExportDialog({ target, upscaled = 0, onClose }: Props) {
  const [originals, setOriginals] = useState(false);
  // only a job started here is downloaded (useJob also picks up an older one)
  const startedHere = useRef<string | null>(null);
  const { job, error, start, running } = useJob("zip-export", (finished) => {
    if (finished.status === "done" && finished.id === startedHere.current) download(finished);
  });
  const own = job !== null && job.id === startedHere.current ? job : null;
  const progress = own?.progress ?? {};
  const result = own?.status === "done" ? own.result : null;
  const busy = own !== null && (own.status === "queued" || own.status === "running");
  // the download needs this dialog: Esc does not close it while packing
  const busyRef = useRef(busy);
  busyRef.current = busy;

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && !busyRef.current) onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  function run() {
    start(async () => {
      const started = await exchangeApi.exportZip(target, originals);
      startedHere.current = started.id;
      return started;
    });
  }

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={busy ? undefined : onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Als Zip exportieren"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex w-full max-w-md flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">📦 Als Zip exportieren</h2>
        <p className="text-neutral-400">
          {scopeText(target)} mit XMP-Dateien und
          Prompt-JSON in ein Zip, dazu Tags, Bewertung, Farblabels und Texte aus dem Katalog. Auf einer anderen
          YAMM-Installation spielt es die Ordneransicht mit „📦 Zip importieren …“ wieder ein.
        </p>
        <label
          className="flex items-center gap-2 text-neutral-300"
          title="Hochskalierte Bilder zeigen ihre hochskalierte Datei; mit dieser Option kommt das Original mit und lässt sich drüben wiederherstellen"
        >
          <input
            type="checkbox"
            checked={originals}
            disabled={busy}
            onChange={(e) => setOriginals(e.target.checked)}
            className="size-3.5 accent-sky-500"
          />
          Originale hochskalierter Bilder mitnehmen{upscaled > 0 ? ` (${fmt(upscaled)})` : ""}
        </label>
        {own?.status === "queued" && <p className="text-xs text-amber-300/80">Wartet, bis die laufende Aufgabe fertig ist …</p>}
        {own?.status === "running" && (
          <p className="text-xs text-sky-300" role="status">
            Packe … {fmt(progress.done)}/{fmt(progress.total)} Dateien · {megabytes(progress.bytes)}
          </p>
        )}
        {result && own && (
          <p className="text-xs text-neutral-300" role="status">
            Fertig: {fmt(result.images)} Bilder, {megabytes(result.bytes)}
            {Number(result.skipped_missing) > 0 && `, ${fmt(result.skipped_missing)} fehlende Dateien übersprungen`}.{" "}
            <button type="button" onClick={() => download(own)} className="text-sky-300 underline hover:text-sky-200">
              Noch einmal herunterladen
            </button>
          </p>
        )}
        {(error ?? (own?.status === "failed" ? own.error : null)) && (
          <p className="text-xs text-red-300">{error ?? own?.error}</p>
        )}
        <div className="flex justify-end gap-2">
          {busy && own && (
            <button
              type="button"
              onClick={() => void jobsApi.cancel(own.id)}
              className="rounded-md border border-red-900 px-3 py-1.5 text-red-200 hover:bg-red-950"
            >
              Abbrechen
            </button>
          )}
          {!busy && (
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-neutral-700 px-3 py-1.5 text-neutral-200 hover:bg-neutral-800"
            >
              Schließen
            </button>
          )}
          {!result && (
            <button
              type="button"
              onClick={run}
              disabled={busy || running}
              className="rounded-md bg-sky-700 px-3 py-1.5 font-medium text-white hover:bg-sky-600 disabled:bg-neutral-700"
            >
              Zip erstellen
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
