import { useEffect, useState } from "react";
import { catalogApi } from "../api";
import type { CatalogStats, SyncJob } from "../types";

interface Props {
  stats: CatalogStats | null;
  onSynced: () => void;
  /** Called after a sync was queued (it queues a maintenance run as well). */
  onStarted?: () => void;
}

const timeFormat = new Intl.DateTimeFormat("de-DE", { dateStyle: "short", timeStyle: "short" });

/** Starts a Darktable → catalog sync and polls it until it finishes. */
export function SyncButton({ stats, onSynced, onStarted }: Props) {
  const [job, setJob] = useState<SyncJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const running = job?.status === "queued" || job?.status === "running";

  useEffect(() => {
    if (!job || !running) return;
    const timer = setTimeout(() => {
      catalogApi
        .sync(job.id)
        .then((next) => {
          setJob(next);
          if (next.status === "done") onSynced();
          if (next.status === "failed") setError(next.error);
        })
        .catch((e: Error) => setError(e.message));
    }, 1000);
    return () => clearTimeout(timer);
  }, [job, running, onSynced]);

  function start() {
    setError(null);
    catalogApi
      .startSync()
      .then((next) => {
        setJob(next);
        onStarted?.();
      })
      .catch((e: Error) => setError(e.message));
  }

  return (
    <div className="flex flex-col items-end gap-0.5 text-xs">
      <button
        type="button"
        onClick={start}
        disabled={running}
        title={stats ? `Quelle: ${stats.darktable_library}` : undefined}
        className="rounded-md border border-neutral-700 px-3 py-1.5 text-neutral-200 hover:bg-neutral-800 disabled:opacity-50"
      >
        {running ? "Gleiche ab …" : "⟳ Mit Darktable abgleichen"}
      </button>
      {error ? (
        <span className="max-w-72 truncate text-red-300" title={error}>
          {error}
        </span>
      ) : (
        stats?.last_synced && (
          <span className="text-neutral-500">Stand: {timeFormat.format(new Date(stats.last_synced))}</span>
        )
      )}
    </div>
  );
}
