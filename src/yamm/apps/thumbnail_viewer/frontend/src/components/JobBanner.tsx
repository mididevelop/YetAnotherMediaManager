import { formatCount, formatDuration } from "@yamm/ui";
import { useEffect, useState } from "react";
import type { DuplicateJob } from "../types";

const POLL_MS = 1500;


/** "noch ca. 12 min" / "noch ca. 1 h 5 min" */
function remaining(seconds: number): string {
  if (seconds < 60) return "noch unter 1 min";
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `noch ca. ${minutes} min` : `noch ca. ${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export const isActive = (job: DuplicateJob | null) => job?.status === "queued" || job?.status === "running";

/** Poll `job` with `fetchJob` while it is queued or running; `onUpdate` gets each new state. */
export function usePolling(
  job: DuplicateJob | null,
  fetchJob: (id: string) => Promise<DuplicateJob>,
  onUpdate: (next: DuplicateJob) => void,
  onError: (e: Error) => void,
) {
  useEffect(() => {
    if (!job || !isActive(job)) return;
    const timer = setTimeout(() => {
      fetchJob(job.id).then(onUpdate).catch(onError);
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job, fetchJob, onUpdate, onError]);
}

/** Texts of a job kind: its noun, the model it loads and what it works on. */
const KINDS: Record<DuplicateJob["kind"], { noun: string; model: string; what: string | null }> = {
  duplicate_scan: { noun: "Scan", model: "ResNet-50", what: null },
  duplicate_analysis: { noun: "Analyse", model: "ResNet-50", what: "Analyse neuer Katalogbilder für die Ähnlichkeitssuche" },
  clip_analysis: { noun: "Analyse", model: "SigLIP", what: "Analyse der Katalogbilder für die Inhaltssuche" },
};

/** Progress of a scan or an analysis (cancellable), or how it ended. */
export function JobBanner({ job, onCancel }: { job: DuplicateJob; onCancel: () => void }) {
  const [now, setNow] = useState(() => Date.now());
  const active = isActive(job);
  const analysis = job.kind !== "duplicate_scan";
  const kind = KINDS[job.kind];

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active]);

  if (job.status === "failed") {
    return (
      <p className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-3 text-sm text-red-200">
        {kind.noun} fehlgeschlagen: <span className="font-mono">{job.error}</span>
      </p>
    );
  }
  if (job.status === "cancelled") {
    const p = job.progress;
    return (
      <p className="rounded-lg border border-amber-900 bg-amber-950/40 px-4 py-3 text-sm text-amber-100" role="status">
        {kind.noun} abgebrochen
        {p && p.encoded > 0 && ` – ${formatCount(p.encoded)} neu analysierte Bilder bleiben gespeichert, der nächste Lauf macht dort weiter`}.
      </p>
    );
  }
  if (!active) return null;
  const p = job.progress;
  const start = Date.parse(job.started_at ?? job.created_at);
  const encoding = p?.phase === "encoding" && p.to_encode > 0;
  const done = p ? p.encoded + p.unreadable : 0;
  const percent = encoding && p ? Math.floor((100 * done) / p.to_encode) : null;
  const phase =
    job.status === "queued" || !p
      ? "Wartet"
      : {
          queued: "Wartet",
          loading: `Lädt das ${kind.model}-Modell`,
          checking: `Prüft ${formatCount(p.total)} ${analysis ? "Katalogbilder" : "Bilder"}`,
          encoding: `Analysiert ${formatCount(done)} / ${formatCount(p.to_encode)} Bilder`,
          comparing: `Vergleicht ${formatCount(p.total)} Bilder`,
          prompts: "Analysiert die Prompt-Texte",
          done: "Fertig",
        }[p.phase];
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-sky-900 bg-sky-950/50 px-4 py-3 text-sm text-sky-100" role="status">
      <div className="flex flex-wrap items-center gap-3">
        <span className="size-3 animate-pulse rounded-full bg-sky-400" />
        <span>{phase}</span>
        {encoding && p && p.reused > 0 && (
          <span className="text-sky-300/70">({formatCount(p.reused)} schon analysiert)</span>
        )}
        <span className="font-mono text-xs text-sky-300/80">{kind.what ?? job.scope ?? ""}</span>
        <span className="ml-auto font-mono text-sky-300">{formatDuration(now - start)}</span>
        {encoding && p?.eta_seconds != null && <span className="text-sky-300">{remaining(p.eta_seconds)}</span>}
        {job.cancellable && (
          <button
            type="button"
            onClick={onCancel}
            className="rounded-md border border-sky-700 px-2.5 py-0.5 text-xs hover:bg-sky-900"
          >
            Abbrechen
          </button>
        )}
      </div>
      {percent !== null && (
        <div
          className="h-1.5 overflow-hidden rounded-full bg-sky-900/60"
          role="progressbar"
          aria-label={analysis ? "Fortschritt der Analyse" : "Analysefortschritt"}
          aria-valuenow={percent}
          aria-valuemin={0}
          aria-valuemax={100}
        >
          <div className="h-full bg-sky-400 transition-[width]" style={{ width: `${percent}%` }} />
        </div>
      )}
    </div>
  );
}
