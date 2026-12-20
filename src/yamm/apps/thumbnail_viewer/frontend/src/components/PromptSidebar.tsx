import { formatCount } from "@yamm/ui";
import { useCallback, useEffect, useState } from "react";
import { catalogApi, promptApi } from "../api";
import { useJob } from "../hooks/useJob";
import type { CatalogJob, Filters, PromptStats } from "../types";
import { PromptInsights } from "./PromptInsights";
import { UnlinkedPrompts } from "./UnlinkedPrompts";


/** "/a/b/c.json: invalid JSON: …" → file name and reason. */
function splitError(message: string): { path: string; reason: string } {
  const at = message.indexOf(".json: ");
  if (at < 0) return { path: "", reason: message };
  return { path: message.slice(0, at + 5), reason: message.slice(at + 7) };
}

interface Props {
  /** Called after an import finished (prompts and links changed). */
  onImported: () => void;
  /** The search by content is available (how images fit their prompt). */
  semantic?: boolean;
  /** Show the images of a filter / these files in the catalog (from the evaluation). */
  onShowFilter?: (patch: Partial<Filters>) => void;
  onShowFiles?: (paths: string[]) => void;
}

/** Prompt numbers plus the button that reads the sidecars of all catalog folders. */
export function PromptSidebar({ onImported, semantic = false, onShowFilter, onShowFiles }: Props) {
  const [stats, setStats] = useState<PromptStats | null>(null);
  const [insights, setInsights] = useState(false);
  const [showUnlinked, setShowUnlinked] = useState(false);
  const [showErrors, setShowErrors] = useState(false);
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
  const errors = result && Array.isArray(result.errors) ? result.errors : [];
  const linkButton = "underline decoration-dotted underline-offset-2 hover:text-neutral-100";

  return (
    <div className="flex flex-col gap-4 p-4 text-sm">
      <section>
        <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-neutral-500">Prompts</h2>
        {stats ? (
          <dl className="grid grid-cols-[1fr_auto] gap-y-1 text-neutral-300">
            <dt>Verschiedene Texte</dt>
            <dd className="text-right font-mono">{formatCount(stats.texts)}</dd>
            <dt>JSON-Dateien</dt>
            <dd className="text-right font-mono">{formatCount(stats.files)}</dd>
            <dt>Bilder mit Prompt</dt>
            <dd className="text-right font-mono">{formatCount(stats.images)}</dd>
            {stats.unlinked > 0 && (
              <>
                <dt>
                  <button type="button" className={linkButton} onClick={() => setShowUnlinked(true)}>
                    JSON-Dateien ohne Bild
                  </button>
                </dt>
                <dd className="text-right font-mono">{formatCount(stats.unlinked)}</dd>
              </>
            )}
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
            ? `Prompts einlesen … ${formatCount(progress?.folders_done)}/${formatCount(progress?.folders)} Ordner`
            : "⟳ Prompts einlesen"}
        </button>
        {result && (
          <p className="text-xs text-neutral-400">
            {formatCount(result.new)} neu · {formatCount(result.updated)} geändert · {formatCount(result.unchanged)} unverändert ·{" "}
            {formatCount(result.linked)} Bilder verknüpft
            {Number(result.unmatched) > 0 && (
              <>
                {" · "}
                <button type="button" className={linkButton} onClick={() => setShowUnlinked(true)}>
                  {formatCount(result.unmatched)} ohne Bild
                </button>
              </>
            )}
            {Number(result.failed) > 0 && (
              <>
                {" · "}
                <button
                  type="button"
                  className={`text-red-300 ${linkButton}`}
                  aria-expanded={showErrors}
                  onClick={() => setShowErrors((v) => !v)}
                >
                  {formatCount(result.failed)} nicht lesbar {showErrors ? "▴" : "▾"}
                </button>
              </>
            )}
          </p>
        )}
        {result && showErrors && errors.length > 0 && (
          <ul className="flex max-h-72 flex-col gap-1.5 overflow-y-auto rounded-md border border-red-900/60 bg-red-950/20 p-2 text-xs">
            {errors.map((message, i) => {
              const { path, reason } = splitError(String(message));
              return (
                <li key={i}>
                  {path && <p className="break-all font-mono text-neutral-300">{path}</p>}
                  <p className="text-red-300">{reason}</p>
                </li>
              );
            })}
            {Number(result.failed) > errors.length && (
              <li className="text-neutral-500">
                … und {formatCount(Number(result.failed) - errors.length)} weitere (im Log unter „prompt import:“)
              </li>
            )}
          </ul>
        )}
        {onShowFilter && onShowFiles && (
          <button
            type="button"
            disabled={!stats?.images}
            onClick={() => setInsights(true)}
            className="rounded-md border border-neutral-700 px-3 py-1.5 text-left hover:bg-neutral-800 disabled:opacity-60"
            title="Generator-Einstellungen und Prompt-Phrasen gegen die Bewertung; Bilder, die schlecht zu ihrem Prompt passen"
          >
            📊 Auswertung …
          </button>
        )}
        {insights && onShowFilter && onShowFiles && (
          <PromptInsights
            semantic={semantic}
            onShowFilter={onShowFilter}
            onShowFiles={onShowFiles}
            onClose={() => setInsights(false)}
          />
        )}
        {showUnlinked && <UnlinkedPrompts onClose={() => setShowUnlinked(false)} onChanged={loadStats} />}
        {job.error && <p className="text-xs text-red-300">{job.error}</p>}
        <p className="text-xs text-neutral-500">
          Beim Aufnehmen eines Ordners in den Katalog werden seine Prompts automatisch mitgelesen.
        </p>
      </section>
    </div>
  );
}
