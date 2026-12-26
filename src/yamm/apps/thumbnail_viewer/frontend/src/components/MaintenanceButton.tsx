import { formatCount } from "@yamm/ui";
import { useEffect, useRef, useState } from "react";
import { maintenanceApi } from "../api";
import type { MaintenanceJob } from "../types";
import type { AdminStatus } from "./AdminMenu";

interface Props {
  /** Changes when a job may have been queued elsewhere (a sync queues one). */
  refreshKey: number;
  /** Called when a finished run changed missing flags. */
  onChanged: () => void;
  /** Reports a running or failed check (the badge on the ⚙ button). */
  onStatus?: (status: AdminStatus) => void;
}

const POLL_MS = 1500;
const active = (job: MaintenanceJob | null) => job?.status === "queued" || job?.status === "running";

/** ⚙ menu entry that starts/monitors the maintenance job: file check + thumbnail pre-generation. */
export function MaintenanceButton({ refreshKey, onChanged, onStatus }: Props) {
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
        // missing flags or damage marks changed, or damaged files were found (maybe marked
        // already by a thumbnail request): counts, filters and tiles need a reload
        const changed =
          next &&
          (next.newly_missing ||
            next.found_again ||
            next.damage_changed ||
            next.thumbnail_errors ||
            next.truncated ||
            next.variants_removed);
        if (fresh && changed) onChanged();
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
  const status: AdminStatus = error || job?.status === "failed" ? "failed" : running ? "running" : "ok";
  useEffect(() => onStatus?.(status), [status, onStatus]);
  const progress =
    running && job
      ? job.status === "queued"
        ? "Prüfung wartet …"
        : `Prüfe ${formatCount(job.checked)}/${formatCount(job.total)}`
      : null;
  const summary =
    job &&
    `Letzte Prüfung: ${formatCount(job.checked)} Dateien in ${job.seconds} s · ${formatCount(job.missing)} Bilder fehlen` +
      (job.newly_missing ? ` (${formatCount(job.newly_missing)} neu)` : "") +
      (job.found_again ? ` · ${formatCount(job.found_again)} wieder da` : "") +
      ` · ${formatCount(job.thumbnails_created)} Vorschaubilder erzeugt` +
      (job.thumbnail_errors ? ` · ${formatCount(job.thumbnail_errors)} nicht lesbar` : "") +
      (job.truncated ? ` · ${formatCount(job.truncated)} abgeschnitten` : "") +
      (job.dated ? ` · ${formatCount(job.dated)} mit Dateidatum datiert` : "") +
      (job.variants_removed ? ` · ${formatCount(job.variants_removed)} PNG/WebP-Varianten aus dem Katalog entfernt` : "") +
      (job.thumbnails_removed ? ` · ${formatCount(job.thumbnails_removed)} alte Vorschaubilder gelöscht` : "") +
      (job.prompts_forgotten ? ` · ${formatCount(job.prompts_forgotten)} Prompts ohne Datei vergessen` : "") +
      (job.companions_dropped ? ` · ${formatCount(job.companions_dropped)} RAW-Dateien ohne ihr JPEG` : "") +
      (job.lenses_named ? ` · ${formatCount(job.lenses_named)} Objektive aus den Dateien nachgetragen` : "") +
      (job.located ? ` · ${formatCount(job.located)} Aufnahmeorte aus den Dateien gelesen` : "") +
      (job.videos_checked ? ` · ${formatCount(job.videos_checked)} Videos auf Browser-Wiedergabe geprüft` : "") +
      (job.posters_renewed ? ` · ${formatCount(job.posters_renewed)} Video-Vorschaubilder neu gewählt` : "");

  return (
    <div className="relative">
      <button
        type="button"
        role="menuitem"
        onClick={start}
        disabled={running}
        className="flex w-full flex-col items-start gap-0.5 rounded-md px-3 py-2 text-left hover:bg-neutral-800 disabled:hover:bg-transparent"
      >
        <span className="text-sm text-neutral-100">🖼 Prüfen &amp; Vorschaubilder</span>
        <span className={`text-xs ${status === "failed" ? "text-red-300" : "text-neutral-400"}`}>
          {error ?? progress ?? summary ?? "Alle Katalogdateien prüfen und Vorschaubilder vorab erzeugen"}
        </span>
      </button>
      {running && job && job.total > 0 && (
        <div className="mx-3 h-0.5 overflow-hidden rounded bg-neutral-800">
          <div className="h-full bg-sky-500 transition-all" style={{ width: `${(job.checked / job.total) * 100}%` }} />
        </div>
      )}
    </div>
  );
}
