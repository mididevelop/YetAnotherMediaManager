import { useEffect, useState } from "react";
import { catalogApi } from "../api";
import type { CatalogJob } from "../types";

const POLL_MS = 1000;
export const jobActive = (job: CatalogJob | null) => job?.status === "queued" || job?.status === "running";

/**
 * Track a catalog job: `start` launches it, the hook polls until it is finished and
 * calls `onDone` once with the finished job. On mount the newest job of `kind` is
 * picked up again, so a running import survives a page reload.
 */
export function useJob(kind: string, onDone?: (job: CatalogJob) => void) {
  const [job, setJob] = useState<CatalogJob | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    catalogApi
      .jobs(kind)
      .then((jobs) => setJob((current) => current ?? jobs[0] ?? null))
      .catch(() => undefined);
  }, [kind]);

  useEffect(() => {
    if (!job || !jobActive(job)) return;
    const timer = setTimeout(() => {
      catalogApi
        .job(job.id)
        .then((next) => {
          setJob(next);
          if (!jobActive(next)) {
            if (next.status === "failed") setError(next.error);
            onDone?.(next);
          }
        })
        .catch((e: Error) => setError(e.message));
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job, onDone]);

  function start(launch: () => Promise<CatalogJob>) {
    setError(null);
    launch()
      .then(setJob)
      .catch((e: Error) => setError(e.message));
  }

  return { job, error, start, running: jobActive(job) };
}
