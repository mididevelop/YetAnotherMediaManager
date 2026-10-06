import { useCallback, useEffect, useState } from "react";
import { catalogApi, promptApi } from "../api";
import { useJob } from "../hooks/useJob";
import type { CatalogJob, PromptStats } from "../types";

const fmt = (v: unknown) => Number(v ?? 0).toLocaleString("de-DE");

interface Props {
  /** Called after an import finished (prompts and links changed). */
  onImported: () => void;
}

/** Prompt numbers plus the button that reads the sidecars of all catalog folders. */
export function PromptSidebar({ onImported }: Props) {
  const [stats, setStats] = useState<PromptStats | null>(null);
  const loadStats = useCallback(() => {
    promptApi.stats().then(setStats).catch(() => undefined);
  }, []);
  useEffect(loadStats, [loadStats]);

  const onDone = useCallback(
    (job: CatalogJob) => {
      loadStats();
      if (job.status === "done") onImported();
    },
    [loadStats, onImported],
  );
  const job = useJob("prompt-import", onDone);
  const progress = job.job?.progress;
  const result = job.job?.status === "done" ? job.job.result : null;

  return (
    <div className="flex flex-col gap-4 p-4 text-sm">
      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-neutral-500">Prompts</h2>
        {stats ? (
          <dl className="grid grid-cols-[1fr_auto] gap-y-1 text-neutral-300">
            <dt>Verschiedene Texte</dt>
            <dd className="text-right font-mono">{fmt(stats.texts)}</dd>
            <dt>JSON-Dateien</dt>
            <dd className="text-right font-mono">{fmt(stats.files)}</dd>
            <dt>Bilder mit Prompt</dt>
            <dd className="text-right font-mono">{fmt(stats.images)}</dd>
          </dl>
        ) : (
          <p className="text-neutral-500">lädt …</p>
        )}
      </section>

      <section className="flex flex-col gap-2">
        <button
          type="button"
          disabled={job.running}
          onClick={() => job.start(() => catalogApi.importPrompts())}
          className="rounded-md border border-neutral-700 px-3 py-1.5 text-left hover:bg-neutral-800 disabled:opacity-60"
          title="Liest die JSON-Dateien neben den Bildern aller Katalog-Ordner (nur lesend)"
        >
          {job.running
            ? `Prompts einlesen … ${fmt(progress?.folders_done)}/${fmt(progress?.folders)} Ordner`
            : "⟳ Prompts einlesen"}
        </button>
        {result && (
          <p className="text-xs text-neutral-400">
            {fmt(result.new)} neu · {fmt(result.updated)} geändert · {fmt(result.unchanged)} unverändert ·{" "}
            {fmt(result.linked)} Bilder verknüpft
            {Number(result.unmatched) > 0 && ` · ${fmt(result.unmatched)} ohne Bild`}
            {Number(result.failed) > 0 && (
              <span
                className="text-red-300"
                title={Array.isArray(result.errors) ? result.errors.join("\n") : undefined}
              >
                {" "}
                · {fmt(result.failed)} nicht lesbar
              </span>
            )}
          </p>
        )}
        {job.error && <p className="text-xs text-red-300">{job.error}</p>}
        <p className="text-xs text-neutral-500">
          Beim Aufnehmen eines Ordners in den Katalog werden seine Prompts automatisch mitgelesen.
        </p>
      </section>
    </div>
  );
}
