import { useEffect, useRef, useState } from "react";
import { upscaleApi } from "../api";
import type { UpscaleItem, UpscaleJob } from "../types";

interface Props {
  /** Changes whenever a job was started, so the queue is reloaded at once. */
  refreshKey: number;
  onOpenFolder: (path: string) => void;
  /** Called whenever more images have been upscaled since the last poll. */
  onItemsDone: () => void;
}

const POLL_MS = 1500;
const ICONS: Record<UpscaleItem["status"], string> = {
  pending: "·",
  running: "⟳",
  done: "✓",
  skipped: "↷",
  failed: "✗",
};

const fileName = (path: string) => path.slice(path.lastIndexOf("/") + 1);
const active = (job: UpscaleJob) => job.status === "queued" || job.status === "running";

/** Header status of the upscale queue with a per-file list of the jobs. */
export function UpscaleQueue({ refreshKey, onOpenFolder, onItemsDone }: Props) {
  const [jobs, setJobs] = useState<UpscaleJob[]>([]);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const running = jobs.some(active);
  const doneCount = jobs.reduce((n, j) => n + j.done, 0);
  const lastDone = useRef<number | null>(null);

  useEffect(() => {
    // the first result only sets the baseline (jobs from before the page load)
    if (lastDone.current !== null && doneCount > lastDone.current) onItemsDone();
    lastDone.current = doneCount;
  }, [doneCount, onItemsDone]);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = () =>
      upscaleApi
        .jobs()
        .then((next) => {
          if (cancelled) return;
          setJobs(next);
          setError(null);
          if (next.some(active)) timer = setTimeout(poll, POLL_MS);
        })
        .catch((e: Error) => !cancelled && setError(e.message));
    void poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [refreshKey]);

  if (!jobs.length) return error ? <span className="text-xs text-red-300">{error}</span> : null;

  const pending = jobs.filter(active);
  const total = pending.reduce((n, j) => n + j.total, 0);
  const finished = pending.reduce((n, j) => n + j.finished, 0);
  const current = pending.find((j) => j.current)?.current;
  const latest = jobs[0];

  return (
    <div className="relative text-xs">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-2 rounded-md border border-violet-800 px-3 py-1.5 text-violet-200 hover:bg-violet-900/40"
        aria-expanded={open}
      >
        {running ? (
          <>
            <span className="animate-spin">⟳</span>
            Hochskalieren {finished}/{total}
            {current && <span className="max-w-40 truncate text-violet-300/70">{fileName(current)}</span>}
          </>
        ) : (
          <>
            ⤢ {latest.done} fertig
            {latest.skipped > 0 && <span className="text-neutral-400">· {latest.skipped} übersprungen</span>}
            {latest.failed > 0 && <span className="text-red-300">· {latest.failed} Fehler</span>}
          </>
        )}
      </button>
      {running && (
        <div className="absolute inset-x-0 -bottom-1 h-0.5 overflow-hidden rounded bg-neutral-800">
          <div className="h-full bg-violet-500 transition-all" style={{ width: `${(finished / total) * 100}%` }} />
        </div>
      )}
      {open && (
        <div className="absolute right-0 z-40 mt-2 max-h-[60vh] w-[28rem] overflow-y-auto rounded-lg border border-neutral-700 bg-neutral-900 p-3 shadow-xl">
          {jobs.map((job) => (
            <section key={job.id} className="mb-3 last:mb-0">
              <header className="mb-1 flex items-center gap-2 text-neutral-400">
                <span>
                  {job.model} · {job.scale}× · {job.finished}/{job.total}
                </span>
                {job.error && <span className="text-red-300">{job.error}</span>}
                <button
                  type="button"
                  onClick={() => {
                    setOpen(false);
                    onOpenFolder(job.output_dir);
                  }}
                  className="ml-auto text-sky-400 hover:text-sky-300"
                >
                  Ergebnisse ansehen →
                </button>
              </header>
              <ul className="space-y-0.5">
                {job.items.map((item) => (
                  <li
                    key={item.output}
                    className={`flex gap-2 ${item.status === "failed" ? "text-red-300" : item.status === "done" ? "text-neutral-200" : "text-neutral-500"}`}
                    title={item.error ?? item.output}
                  >
                    <span className="w-3 shrink-0 text-center">{ICONS[item.status]}</span>
                    <span className="truncate">{fileName(item.input)}</span>
                    <span className="ml-auto shrink-0 text-neutral-500">
                      {item.seconds !== null ? `${item.seconds} s` : ""}
                      {item.status === "skipped" ? "existiert" : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
