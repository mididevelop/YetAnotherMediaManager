import { formatCount } from "@yamm/ui";
import { useState } from "react";
import type { CaptionJob, Topic } from "../types";
import { captionActive, remaining } from "./CaptionBanner";


/** Progress of suggesting names for topics (cancellable), or how it ended. */
export function TopicNamesBanner({ job, onCancel, onDismiss }: { job: CaptionJob; onCancel: () => void; onDismiss: () => void }) {
  const p = job.progress;
  const active = captionActive(job);
  const total = p?.total ?? job.params.topics ?? 0;
  const result = job.result ?? p;
  let text: string;
  if (job.status === "failed") text = `Namen vorschlagen fehlgeschlagen: ${job.error}`;
  else if (!active) {
    text = `Namen vorschlagen ${job.status === "cancelled" ? "abgebrochen" : "fertig"}: ${formatCount(result?.written ?? 0)} Themen mit Vorschlägen`;
    if (result?.skipped) text += `, ${formatCount(result.skipped)} übersprungen`;
    if (result?.failed) text += `, ${formatCount(result.failed)} ohne brauchbaren Namen`;
  } else if (!p || job.status === "queued") text = "Namen vorschlagen: wartet";
  else if (p.phase === "loading") text = "Lädt das Bildmodell";
  else text = `Schlägt Namen vor: ${formatCount(p.processed)} / ${formatCount(total)} Themen`;
  const colour =
    job.status === "failed"
      ? "border-red-900 bg-red-950/60 text-red-200"
      : active
        ? "border-violet-900 bg-violet-950/40 text-violet-100"
        : "border-emerald-900 bg-emerald-950/40 text-emerald-200";
  return (
    <div className={`flex flex-wrap items-center gap-3 rounded-lg border px-4 py-2 text-sm ${colour}`} role="status">
      {active && <span className="size-3 animate-pulse rounded-full bg-violet-400" />}
      <span>{text}</span>
      {active && p?.last_title && <span className="text-violet-300/80">zuletzt: „{p.last_title}“</span>}
      {active && p?.phase === "describing" && p.eta_seconds != null && p.processed > 0 && (
        <span className="ml-auto text-violet-300">{remaining(p.eta_seconds)}</span>
      )}
      {active && job.cancellable && (
        <button type="button" onClick={onCancel} className="rounded-md border border-violet-700 px-2.5 py-0.5 text-xs hover:bg-violet-900">
          Abbrechen
        </button>
      )}
      {!active && (
        <button type="button" onClick={onDismiss} className="ml-auto text-xs hover:text-white" aria-label="Meldung schließen">
          ✕
        </button>
      )}
    </div>
  );
}

/** The suggested names of a topic: the best one, the others on demand; a click takes one over. */
export function TopicSuggestions({
  topic,
  disabled,
  onAdopt,
  onDiscard,
}: {
  topic: Topic;
  disabled: boolean;
  onAdopt: (name: string) => void;
  onDiscard: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [best, ...others] = topic.suggestions;
  if (!best) return null;
  const adopt = (name: string) => (
    <button
      key={name}
      type="button"
      disabled={disabled}
      onClick={() => onAdopt(name)}
      title={`Das Thema „${name}“ nennen`}
      aria-label={`${topic.name} „${name}“ nennen`}
      className="truncate rounded px-1.5 py-0.5 text-left text-violet-200 hover:bg-violet-900/60 hover:text-white disabled:opacity-50"
    >
      ✓ {name}
    </button>
  );
  return (
    <div className="mt-1 flex flex-col gap-0.5 rounded-lg border border-violet-900 bg-violet-950/30 p-1 text-xs">
      {adopt(best)}
      {open && others.map(adopt)}
      <span className="flex justify-between px-1.5 text-neutral-400">
        {others.length > 0 ? (
          <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="hover:text-white">
            {open ? "weniger" : `${others.length} weitere`}
          </button>
        ) : (
          <span />
        )}
        <button
          type="button"
          disabled={disabled}
          onClick={onDiscard}
          title="Vorschläge verwerfen"
          aria-label={`Vorschläge für ${topic.name} verwerfen`}
          className="hover:text-white"
        >
          ✕
        </button>
      </span>
    </div>
  );
}
