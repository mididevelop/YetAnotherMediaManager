import { formatDuration } from "@yamm/ui";
import { useEffect, useRef, useState } from "react";
import { captionApi, catalogThumbnailUrl } from "../api";
import type { CaptionJob } from "../types";

interface Props {
  job: CaptionJob;
  /** The job changed (progress, finished, cancelled). */
  onUpdate: (job: CaptionJob) => void;
  /** An image got its texts (while running), to show them in the grid. */
  onDescribed: (imageId: number) => void;
  onDismiss: () => void;
}

const POLL_MS = 2000;
const fmt = (n: number) => n.toLocaleString("de-DE");
export const captionActive = (job: CaptionJob | null) => job?.status === "queued" || job?.status === "running";

/** "noch ca. 12 min" */
export function remaining(seconds: number): string {
  if (seconds < 60) return "noch unter 1 min";
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `noch ca. ${minutes} min` : `noch ca. ${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/** Progress of writing titles and descriptions (cancellable), or how it ended. */
export function CaptionBanner({ job, onUpdate, onDescribed, onDismiss }: Props) {
  const [now, setNow] = useState(() => Date.now());
  const [error, setError] = useState<string | null>(null);
  const active = captionActive(job);
  // the parent's callbacks may change on every render; polling must not restart for them
  const update = useRef(onUpdate);
  update.current = onUpdate;
  const described = useRef(onDescribed);
  described.current = onDescribed;

  useEffect(() => {
    if (!active) return;
    const timer = setTimeout(() => {
      captionApi
        .job(job.id)
        .then((next) => update.current(next))
        .catch((e: Error) => setError(e.message));
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job, active]);

  const last = job.progress?.last_image_id ?? null;
  useEffect(() => {
    if (last !== null) described.current(last);
  }, [last]);

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active]);

  // a tag proposal run has no `fields` among its parameters
  const tagging = !("fields" in job.params);
  const p = job.progress;
  const result = job.result ?? (p && { images: p.total, written: p.written, skipped: p.skipped, failed: p.failed });
  const counts = result
    ? [
        `${fmt(result.written)} ${tagging ? "mit Tag-Vorschlägen" : "beschrieben"}`,
        result.skipped > 0 && `${fmt(result.skipped)} übersprungen`,
        result.failed > 0 && `${fmt(result.failed)} nicht lesbar`,
      ]
        .filter(Boolean)
        .join(", ")
    : "";
  const close = (
    <button type="button" onClick={onDismiss} className="ml-auto text-xs hover:text-white" aria-label="Meldung schließen">
      ✕
    </button>
  );

  if (job.status === "failed") {
    return (
      <p className="mb-3 flex items-center gap-3 rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">
        {tagging ? "Tag-Vorschläge" : "Beschreiben"} fehlgeschlagen: <span className="font-mono">{job.error}</span>
        {close}
      </p>
    );
  }
  if (!active) {
    const cancelled = job.status === "cancelled";
    return (
      <p
        className={`mb-3 flex items-center gap-3 rounded-lg border px-4 py-2 text-sm ${cancelled ? "border-amber-900 bg-amber-950/40 text-amber-100" : "border-emerald-900 bg-emerald-950/40 text-emerald-200"}`}
        role="status"
      >
        {tagging ? "Tag-Vorschläge" : "Beschreiben"} {cancelled ? "abgebrochen" : "fertig"}: {counts}.
        {cancelled && !tagging && " Geschriebene Texte bleiben."}
        {tagging && !cancelled && result && result.written > 0 && " Die Vorschläge (◆) stehen bei „Tags vorschlagen“ und unter dem Tag-Feld."}
        {close}
      </p>
    );
  }
  const total = p?.total ?? job.params.images ?? 0;
  const done = p?.processed ?? 0;
  const percent = total ? Math.floor((100 * done) / total) : 0;
  const phase =
    job.status === "queued" || !p || p.phase === "queued"
      ? "Wartet"
      : p.phase === "loading"
        ? "Lädt das Bildmodell"
        : `${tagging ? "Schlägt Tags vor für" : "Beschreibt"} ${fmt(done)} / ${fmt(total)} Bilder`;
  const start = Date.parse(job.started_at ?? job.created_at);
  return (
    <div className="mb-3 flex flex-col gap-2 rounded-lg border border-violet-900 bg-violet-950/40 px-4 py-3 text-sm text-violet-100" role="status">
      <div className="flex flex-wrap items-center gap-3">
        <span className="size-3 animate-pulse rounded-full bg-violet-400" />
        <span>{phase}</span>
        {counts && done > 0 && <span className="text-violet-300/70">({counts})</span>}
        <span className="ml-auto font-mono text-violet-300">{formatDuration(now - start)}</span>
        {p?.phase === "describing" && p.eta_seconds != null && <span className="text-violet-300">{remaining(p.eta_seconds)}</span>}
        {job.cancellable && (
          <button
            type="button"
            onClick={() => captionApi.cancel(job.id).then(onUpdate).catch((e: Error) => setError(e.message))}
            className="rounded-md border border-violet-700 px-2.5 py-0.5 text-xs hover:bg-violet-900"
          >
            Abbrechen
          </button>
        )}
      </div>
      {p?.last_image_id != null && (
        <div className="flex items-center gap-2 text-xs text-violet-200/80">
          <img src={catalogThumbnailUrl(p.last_image_id, 256)} alt="" className="size-8 rounded object-cover" />
          zuletzt: „{p.last_title ?? "–"}“
        </div>
      )}
      <div
        className="h-1.5 overflow-hidden rounded-full bg-violet-900/60"
        role="progressbar"
        aria-label="Fortschritt der Beschreibung"
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div className="h-full bg-violet-400 transition-[width]" style={{ width: `${percent}%` }} />
      </div>
      {error && <span className="text-red-300">{error}</span>}
    </div>
  );
}
