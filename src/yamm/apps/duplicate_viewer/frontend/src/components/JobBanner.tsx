import { useEffect, useState } from "react";
import { formatDuration } from "../format";
import type { Job } from "../types";

export function JobBanner({ job }: { job: Job }) {
  const [now, setNow] = useState(() => Date.now());
  const active = job.status === "queued" || job.status === "running";

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active]);

  const start = Date.parse(job.started_at ?? job.created_at);
  const end = job.finished_at ? Date.parse(job.finished_at) : now;
  const folder = String(job.params.folder ?? "");

  if (job.status === "failed") {
    return (
      <div className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-3 text-sm text-red-200">
        Scan fehlgeschlagen: <span className="font-mono">{job.error}</span>
      </div>
    );
  }
  if (!active) return null;
  return (
    <div className="flex items-center gap-3 rounded-lg border border-sky-900 bg-sky-950/50 px-4 py-3 text-sm text-sky-100">
      <span className="size-3 animate-pulse rounded-full bg-sky-400" />
      {job.status === "queued" ? "Wartet" : "Analysiere"} <span className="font-mono">{folder}</span>
      <span className="ml-auto font-mono text-sky-300">{formatDuration(end - start)}</span>
      <span className="text-sky-300/70">(erster Scan lädt das ResNet-50-Modell)</span>
    </div>
  );
}
