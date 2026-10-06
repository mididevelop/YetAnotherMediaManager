import { useEffect, useRef, useState } from "react";
import { maintenanceApi } from "../api";
import type { MaintenanceJob } from "../types";

interface Props {
  /** Changes when a job may have been queued elsewhere (a sync queues one). */
  refreshKey: number;
  /** Called when a finished run changed missing flags. */
  onChanged: () => void;
}

const POLL_MS = 1500;
const fmt = (n: number) => n.toLocaleString("de-DE");
const active = (job: MaintenanceJob | null) => job?.status === "queued" || job?.status === "running";

/** Starts/monitors the maintenance job: file check + thumbnail pre-generation. */
export function MaintenanceButton({ refreshKey, onChanged }: Props) {
  const [job, setJob] = useState<MaintenanceJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [poll, setPoll] = useState(0);
  // id of the last finished job already handled; `undefined` until the first load, so a
  // run that finished before the page was opened does not trigger `onChanged`
  const seenDone = useRef<string | null | undefined>(undefined);

  useEffect(() => {
    let cancelled = false;
    maintenanceApi
      .latest()
      .then((next) => {
        if (cancelled) return;
        setJob(next);
        const doneId = next?.status === "done" ? next.id : null;
        const fresh = doneId !== null && seenDone.current !== undefined && seenDone.current !== doneId;
        if (fresh && next && (next.newly_missing || next.found_again)) onChanged();
        if (doneId !== null || seenDone.current === undefined) seenDone.current = doneId;
      })
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [refreshKey, poll, onChanged]);

  useEffect(() => {
    if (!active(job)) return;
    const timer = setTimeout(() => setPoll((p) => p + 1), POLL_MS);
    return () => clearTimeout(timer);
  }, [job]);

  function start() {
    setError(null);
    maintenanceApi
      .start()
      .then(setJob)
      .catch((e: Error) => setError(e.message));
  }

  const running = active(job);
  const summary =
    job &&
    `Letzte Prüfung: ${fmt(job.checked)} Dateien in ${job.seconds} s · ${fmt(job.missing)} Bilder fehlen` +
      (job.newly_missing ? ` (${fmt(job.newly_missing)} neu)` : "") +
      (job.found_again ? ` · ${fmt(job.found_again)} wieder da` : "") +
      ` · ${fmt(job.thumbnails_created)} Vorschaubilder erzeugt` +
      (job.thumbnail_errors ? ` · ${fmt(job.thumbnail_errors)} nicht lesbar` : "") +
      (job.dated ? ` · ${fmt(job.dated)} mit Dateidatum datiert` : "");

  return (
    <div className="relative flex flex-col items-end text-xs">
      <button
        type="button"
        onClick={start}
        disabled={running}
        title={error ?? summary ?? "Alle Katalogdateien prüfen und Vorschaubilder vorab erzeugen"}
        className="rounded-md border border-neutral-700 px-3 py-1.5 text-neutral-200 hover:bg-neutral-800 disabled:opacity-70"
      >
        {running && job
          ? job.status === "queued"
            ? "Prüfung wartet …"
            : `Prüfe ${fmt(job.checked)}/${fmt(job.total)}`
          : "🖼 Prüfen & Vorschaubilder"}
      </button>
      {running && job && job.total > 0 && (
        <div className="absolute inset-x-0 -bottom-1 h-0.5 overflow-hidden rounded bg-neutral-800">
          <div className="h-full bg-sky-500 transition-all" style={{ width: `${(job.checked / job.total) * 100}%` }} />
        </div>
      )}
      {error && <span className="max-w-60 truncate text-red-300">{error}</span>}
    </div>
  );
}
