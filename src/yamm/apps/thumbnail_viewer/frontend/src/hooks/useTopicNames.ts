import { useCallback, useEffect, useRef, useState } from "react";
import { captionApi } from "../api";
import { useFeature } from "../catalog";
import { captionActive } from "../components/CaptionBanner";
import type { CaptionJob } from "../types";

const POLL_MS = 3000;

/**
 * The job that suggests names for topics: whether it can run, its state (followed while it
 * runs, also after a reload) and starting it. `onChange` is called when topics got names.
 */
export function useTopicNames(onChange: () => void, onError: (message: string) => void) {
  const offered = useFeature("captioner");
  const [available, setAvailable] = useState(false);
  const [job, setJob] = useState<CaptionJob | null>(null);
  const changed = useRef(onChange);
  changed.current = onChange;
  const failed = useRef(onError);
  failed.current = onError;

  useEffect(() => {
    captionApi
      .status()
      .then((s) => setAvailable(s.available))
      .catch(() => undefined);
    captionApi
      .topicJobs()
      .then((jobs) => setJob((current) => current ?? jobs.find(captionActive) ?? null))
      .catch(() => undefined);
  }, []);

  const active = captionActive(job);
  useEffect(() => {
    if (!job || !active) return;
    const timer = setTimeout(() => {
      captionApi
        .job(job.id)
        .then(setJob)
        // a short outage must not end the polling: look at the same job again
        .catch(() => setJob((current) => current && { ...current }));
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job, active]);

  const written = job?.progress?.written ?? 0;
  useEffect(() => {
    if (written > 0) changed.current();
  }, [written]);

  const start = useCallback((ids: number[] | null) => {
    captionApi
      .nameTopics(ids)
      .then(setJob)
      .catch((e: Error) => failed.current(e.message));
  }, []);
  const cancel = useCallback((id: string) => {
    captionApi
      .cancel(id)
      .then(setJob)
      .catch((e: Error) => failed.current(e.message));
  }, []);

  return { available: available && offered, job, active, start, cancel, dismiss: () => setJob(null) };
}
