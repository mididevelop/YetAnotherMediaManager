import { formatCount } from "@yamm/ui";
import { useCallback, useEffect, useRef, useState } from "react";
import { catalogThumbnailUrl, searchApi } from "../api";
import type { DuplicateJob, SearchStats, SemanticPage } from "../types";
import { isActive, JobBanner, usePolling } from "./JobBanner";

interface Props {
  page: SemanticPage;
  /** An analysis finished: more images can be found now. */
  onAnalysed: () => void;
}


/**
 * Head of the search by content: what was searched, how much of the catalog is analysed,
 * and the analysis of the missing images (started here, or after an import).
 */
export function ContentBanner({ page, onAnalysed }: Props) {
  const [stats, setStats] = useState<SearchStats | null>(null);
  const [job, setJob] = useState<DuplicateJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const showError = useCallback((e: Error) => setError(e.message), []);
  // the parent's callback may change on every render; polling must not restart for it
  const analysed = useRef(onAnalysed);
  analysed.current = onAnalysed;

  const refreshStats = useCallback(() => {
    searchApi.stats().then(setStats).catch(showError);
  }, [showError]);

  // the counts, and an analysis already running (e.g. after an import)
  useEffect(() => {
    refreshStats();
    searchApi
      .jobs()
      .then((jobs) => {
        const running = jobs.find(isActive);
        if (running) setJob((current) => current ?? running);
      })
      .catch(showError);
  }, [refreshStats, showError]);

  const jobUpdated = useCallback(
    (next: DuplicateJob) => {
      // a finished analysis needs no banner: the counts tell the outcome
      setJob(next.status === "done" ? null : next);
      if (!isActive(next)) {
        refreshStats();
        analysed.current();
      }
    },
    [refreshStats],
  );
  usePolling(job, searchApi.job, jobUpdated, showError);

  function start() {
    setError(null);
    searchApi.analyse().then(setJob).catch(showError);
  }

  function cancel() {
    if (job) searchApi.cancel(job.id).then(setJob).catch(showError);
  }

  const analysing = isActive(job);
  const all = stats ? stats.analysed + stats.unanalysed : null;
  return (
    <div className="mb-4 flex flex-col gap-2">
      <div
        className="flex items-center gap-3 rounded-lg border border-violet-900 bg-violet-950/30 p-3 text-sm text-neutral-200"
        role="status"
      >
        {page.source && (
          <img
            src={catalogThumbnailUrl(page.source.id, 256, page.source.filename)}
            alt=""
            className="size-16 shrink-0 rounded bg-neutral-800 object-cover"
          />
        )}
        <div className="flex min-w-0 flex-col gap-1">
          <span>
            {page.source ? (
              <>
                Inhalt ähnlich zu <strong>{page.source.filename}</strong>, ähnlichste zuerst
              </>
            ) : (
              <>
                Inhalt „<strong>{page.query}</strong>“, passendste zuerst
              </>
            )}
            {page.total > 0 && ` (${formatCount(page.total)} Bilder)`}; die übrigen Filter gelten.
          </span>
          {page.source && !page.indexed && (
            <span className="text-amber-300">
              {page.source.filename} ist noch nicht für die Inhaltssuche analysiert.
            </span>
          )}
          {stats && stats.unanalysed > 0 && (
            <span className={stats.analysed === 0 ? "text-amber-300" : "text-neutral-400"}>
              {stats.analysed === 0
                ? "Noch kein Bild ist für die Inhaltssuche analysiert"
                : `${formatCount(stats.analysed)} von ${formatCount(all!)} Bildern analysiert`}
              {analysing ? " – die Analyse läuft, weitere Bilder folgen." : "; nur analysierte Bilder werden gefunden."}
            </span>
          )}
        </div>
        {stats?.available && stats.unanalysed > 0 && !analysing && (
          <button
            type="button"
            onClick={start}
            title={`Katalogbilder ohne Analyse für die Inhaltssuche analysieren (Modell ${stats.model}; läuft nach jedem Import auch von selbst)`}
            className="ml-auto shrink-0 rounded-lg border border-violet-700 px-3 py-1.5 text-xs text-violet-100 hover:bg-violet-900/50"
          >
            {formatCount(stats.unanalysed)} fehlende analysieren
          </button>
        )}
      </div>
      {job && <JobBanner job={job} onCancel={cancel} />}
      {error && <p className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>}
    </div>
  );
}
