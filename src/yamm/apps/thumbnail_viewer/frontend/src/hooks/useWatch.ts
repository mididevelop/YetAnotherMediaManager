import { useCallback, useEffect, useRef, useState } from "react";
import { watchApi } from "../api";
import type { CatalogJob, WatchFolder, WatchState } from "../types";
import { jobActive } from "./useJob";

/** Poll slowly while idle (the server checks on its own), fast while the watch imports. */
const IDLE_MS = 30_000;
const BUSY_MS = 1500;

/** Whether `folder` is watched itself or through a watched parent with its sub-folders. */
export function watchOf(state: WatchState | null, folder: string): WatchFolder | null {
  return (
    state?.folders.find((w) => w.path === folder || (w.recursive && folder.startsWith(`${w.path}/`))) ?? null
  );
}

/**
 * State of the folder watch with its actions. `onImported` is called once each time an
 * import started by the watch has finished, so the catalog can reload.
 */
export function useWatch(onImported?: (job: CatalogJob) => void) {
  const [state, setState] = useState<WatchState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // "<job id>:<active|done>" of the newest watch import; undefined until the first state
  const seen = useRef<string | null | undefined>(undefined);

  const update = useCallback(
    (next: WatchState) => {
      setState(next);
      const job = next.job;
      if (job && !jobActive(job)) {
        // a job finished since the last state is news, even one that ran between two polls
        if (seen.current !== undefined && seen.current !== `${job.id}:done`) onImported?.(job);
        seen.current = `${job.id}:done`;
      } else {
        seen.current = job ? `${job.id}:active` : null;
      }
    },
    [onImported],
  );

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      watchApi
        .state()
        .then((next) => !cancelled && update(next))
        .catch(() => undefined);
    if (state === null) void load();
    const timer = setTimeout(load, jobActive(state?.job ?? null) ? BUSY_MS : IDLE_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [state, update]);

  async function run(action: () => Promise<WatchState>) {
    setBusy(true);
    setError(null);
    try {
      update(await action());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return {
    state,
    error,
    busy,
    add: (folder: string, recursive: boolean) => run(() => watchApi.add(folder, recursive)),
    remove: (id: number) => run(() => watchApi.remove(id)),
    check: () => run(watchApi.check),
  };
}
