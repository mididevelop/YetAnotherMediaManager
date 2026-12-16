import { useCallback, useEffect, useMemo, useState } from "react";
import { filesApi, type RepairMode } from "../api";
import { useJob } from "../hooks/useJob";
import type { CatalogImage, CatalogJob } from "../types";

interface Props {
  /** the selected images whose files are truncated */
  images: CatalogImage[];
  /** the job finished: these images show their repaired file now */
  onRepaired: (ids: number[]) => void;
  onClose: () => void;
}

const plural = (n: number, one: string, many: string) => `${n.toLocaleString("de-DE")} ${n === 1 ? one : many}`;

const MODES: { value: RepairMode; label: string; text: string }[] = [
  {
    value: "crop",
    label: "Zuschneiden",
    text: "Der fehlende Teil unten wird abgeschnitten: das Bild wird kleiner, zeigt aber nur, was die Datei enthält. Bei progressiven JPEGs (ganzes Bild unscharf statt grauem Streifen) geht das nicht.",
  },
  {
    value: "rewrite",
    label: "Nur neu schreiben",
    text: "Gleiche Größe, der fehlende Teil bleibt als graue (JPEG) bzw. schwarze (PNG) Fläche. Danach öffnet jedes Programm die Datei ohne Fehler.",
  },
];

/**
 * Repair truncated image files (a catalog job): each file is decoded tolerantly and written
 * anew under its name, the old file goes into the trash. Tags, rating, texts and sidecars
 * stay; the notes get a line about the repair.
 */
export function RepairDialog({ images, onRepaired, onClose }: Props) {
  const [mode, setMode] = useState<RepairMode>("crop");
  const [started, setStarted] = useState(false);
  const ids = useMemo(() => images.map((img) => img.id), [images]);
  const onDone = useCallback(
    (job: CatalogJob) => {
      if (job.status === "done") onRepaired(ids);
    },
    [onRepaired, ids],
  );
  const repair = useJob("file-repair", onDone);
  const job = started ? repair.job : null;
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
    repair.start(() => filesApi.repair(ids, mode));
  }

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Beschädigte Dateien reparieren"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex w-full max-w-lg flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">{plural(images.length, "abgeschnittene Datei", "abgeschnittene Dateien")} reparieren</h2>
        <p className="text-neutral-300">
          Die fehlenden Daten kommen nicht zurück – heil wird eine Datei nur aus ihrer Quelle (Original, Sicherung, erneuter Download).
          Die Reparatur schreibt das Lesbare als vollständige Datei unter demselben Namen; die alte Datei kommt in den Papierkorb.
          Tags, Bewertung, Texte und Sidecars bleiben, die Notizen vermerken die Reparatur. Nur JPEG und PNG.
        </p>
        <fieldset className="flex flex-col gap-2" disabled={started}>
          {MODES.map((m) => (
            <label key={m.value} className="flex items-start gap-2 rounded-lg border border-neutral-800 p-2">
              <input
                type="radio"
                name="repair-mode"
                value={m.value}
                checked={mode === m.value}
                onChange={() => setMode(m.value)}
                className="mt-0.5"
              />
              <span>
                {m.label}
                <span className="block text-xs text-neutral-400">{m.text}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <p role="status" className="text-xs">
          {job?.status === "queued" && <span className="text-amber-300/80">Wartet, bis die laufende Aufgabe fertig ist …</span>}
          {job?.status === "running" && (
            <span className="text-sky-300">
              Repariere … {Number(job.progress?.done ?? 0)}/{Number(job.progress?.total ?? images.length)}
            </span>
          )}
          {result && (
            <span className="text-emerald-300">
              {plural(Number(result.repaired), "Datei", "Dateien")} repariert
              {Number(result.cropped) > 0 && ` (${Number(result.cropped)} zugeschnitten)`}
              {Number(result.intact) > 0 && ` · ${plural(Number(result.intact), "Datei war", "Dateien waren")} schon heil`}
              {Number(result.skipped) > 0 && ` · ${plural(Number(result.skipped), "Bild", "Bilder")} nicht abgeschnitten, übersprungen`}
            </span>
          )}
          {repair.error && <span className="text-red-300">{repair.error}</span>}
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
              Reparieren
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
