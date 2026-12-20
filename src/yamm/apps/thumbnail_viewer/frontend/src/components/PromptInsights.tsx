import { formatCount } from "@yamm/ui";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { catalogThumbnailUrl, promptApi, searchApi } from "../api";
import { settingFilter } from "../generator";
import type {
  CoverageReport,
  Filters,
  GeneratorStats,
  PhraseEffect,
  PromptFit,
  PromptPhrase,
  PromptPhrases,
  SettingStats,
} from "../types";

type Section = "generator" | "phrases" | "fit" | "coverage";
type Dimension = "model" | "sampler" | "steps" | "cfg";

interface Props {
  /** The search by content is available (the fit needs it). */
  semantic: boolean;
  onShowFilter: (patch: Partial<Filters>) => void;
  onShowFiles: (paths: string[]) => void;
  onClose: () => void;
}

const share = (part: number, whole: number) => (whole ? `${Math.round((100 * part) / whole)} %` : "–");
const DIMENSIONS: { key: Dimension; label: string }[] = [
  { key: "model", label: "Modell" },
  { key: "sampler", label: "Sampler" },
  { key: "steps", label: "Steps" },
  { key: "cfg", label: "CFG" },
];
/** Thumbnails of poor fits shown in the dialog. */
const SHOWN_FITS = 60;

function useLoad<T>(load: () => Promise<T>, active: boolean): { data: T | null; error: string | null; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [key, setKey] = useState(0);
  useEffect(() => {
    if (!active) return;
    let current = true;
    setError(null);
    load()
      .then((d) => current && setData(d))
      .catch((e: Error) => current && setError(e.message));
    return () => {
      current = false;
    };
    // `load` is a fixed API call
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, key]);
  return { data, error, reload: () => setKey((k) => k + 1) };
}

function SettingTable({ label, rows, onShow }: { label: string; rows: SettingStats[]; onShow: (value: string | number) => void }) {
  if (rows.length === 0) return null;
  return (
    <table className="w-full text-xs" aria-label={label}>
      <thead className="text-neutral-500">
        <tr>
          <th className="py-1 text-left font-normal">{label}</th>
          <th className="text-right font-normal">Bilder</th>
          <th className="text-right font-normal" title="Mittlere Sterne der bewerteten, nicht abgelehnten Bilder">Ø ★</th>
          <th className="text-right font-normal" title="Anteil mit 4 oder 5 Sternen">gut</th>
          <th className="text-right font-normal" title="Anteil abgelehnter Bilder">abgelehnt</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={String(row.value)} className="border-t border-neutral-800">
            <td className="max-w-56 truncate py-1 pr-2">
              <button
                type="button"
                onClick={() => onShow(row.value)}
                className="truncate text-left text-sky-200 hover:underline"
                title={`Die ${formatCount(row.images)} Bilder im Katalog zeigen`}
              >
                {row.value}
              </button>
            </td>
            <td className="text-right font-mono">{formatCount(row.images)}</td>
            <td className="text-right font-mono" title={`${formatCount(row.rated)} bewertet`}>
              {row.mean_rating === null ? "–" : row.mean_rating.toFixed(1)}
            </td>
            <td className="text-right font-mono">{share(row.good, row.images)}</td>
            <td className={`text-right font-mono ${row.rejected / Math.max(row.images, 1) >= 0.3 ? "text-red-300" : ""}`}>
              {share(row.rejected, row.images)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function PhraseList({ title, phrases, onShow }: { title: string; phrases: PromptPhrase[]; onShow: (phrase: string) => void }) {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-1">
      <h3 className="text-xs font-semibold text-neutral-300">{title}</h3>
      {phrases.length === 0 && <p className="text-xs text-neutral-500">keine deutlichen</p>}
      <ul className="flex flex-col gap-0.5 text-xs">
        {phrases.map((p) => (
          <li key={p.phrase} className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onShow(p.phrase)}
              className="min-w-0 flex-1 truncate text-left text-sky-200 hover:underline"
              title="Bilder mit dieser Phrase im Prompt zeigen"
            >
              {p.phrase}
            </button>
            <span className="font-mono text-neutral-400" title="bei guten / bei abgelehnten Bildern">
              {formatCount(p.good)} / {formatCount(p.rejected)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function EffectList({ title, effects, onShow }: { title: string; effects: PhraseEffect[]; onShow: (phrase: string) => void }) {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-1">
      <h3 className="text-xs font-semibold text-neutral-300">{title}</h3>
      {effects.length === 0 && <p className="text-xs text-neutral-500">keine</p>}
      <ul className="flex flex-col gap-0.5 text-xs">
        {effects.map((e) => (
          <li key={e.phrase} className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onShow(e.phrase)}
              className="min-w-0 flex-1 truncate text-left text-sky-200 hover:underline"
              title="Bilder mit dieser Phrase im Prompt zeigen"
            >
              {e.phrase}
            </button>
            <span
              className="font-mono text-neutral-400"
              title={`Wirkung in Standardabweichungen · ${formatCount(e.images)} Bilder, ${formatCount(e.texts)} Prompts`}
            >
              {e.effect >= 0 ? "+" : "−"}
              {Math.abs(e.effect).toFixed(1)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The full-text query that finds a phrase (a LoRA by its name). */
const phraseQuery = (phrase: string) => `"${phrase.replace(/^lora:/, "").replaceAll('"', "")}"`;

/**
 * What the prompts tell: generator settings against ratings, phrases of good and of
 * rejected images, images that fit their prompt poorly. Nothing is changed; every entry
 * leads to its images in the catalog.
 */
export function PromptInsights({ semantic, onShowFilter, onShowFiles, onClose }: Props) {
  const [section, setSection] = useState<Section>("generator");
  const generators = useLoad<GeneratorStats>(promptApi.generators, section === "generator");
  const phrases = useLoad<PromptPhrases>(promptApi.phrases, section === "phrases");
  const fit = useLoad<PromptFit>(searchApi.promptFit, section === "fit" && semantic);
  const coverage = useLoad<CoverageReport>(searchApi.coverageReport, section === "coverage" && semantic);
  const [analysing, setAnalysing] = useState<string | null>(null);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const show = (patch: Partial<Filters>) => {
    onShowFilter(patch);
    onClose();
  };
  const showFiles = (paths: string[]) => {
    onShowFiles(paths);
    onClose();
  };
  function analyse() {
    searchApi
      .analyse()
      .then(() => setAnalysing("Die Analyse läuft im Hintergrund (⟳ oben); danach hier neu laden."))
      .catch((e: Error) => setAnalysing(e.message));
  }

  const tab = (key: Section, label: string, enabled = true) => (
    <button
      type="button"
      role="tab"
      aria-selected={section === key}
      disabled={!enabled}
      onClick={() => setSection(key)}
      className={`rounded-md px-3 py-1 text-xs ${section === key ? "bg-sky-700 text-white" : "text-neutral-300 hover:bg-neutral-800"} disabled:opacity-40`}
      title={enabled ? undefined : "Braucht die Inhaltssuche (clip-Extra)"}
    >
      {label}
    </button>
  );

  return createPortal(
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Prompt-Auswertung"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-3xl flex-col gap-3 overflow-y-auto rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <div className="flex items-center gap-3">
          <h2 className="flex-1 text-base font-semibold">Prompt-Auswertung</h2>
          <div role="tablist" className="flex gap-1">
            {tab("generator", "Generator")}
            {tab("phrases", "Phrasen")}
            {tab("fit", "Passung", semantic)}
            {tab("coverage", "Abdeckung", semantic)}
          </div>
        </div>

        {section === "generator" && (
          <>
            <p className="text-xs text-neutral-400">
              Welche Einstellungen bei dir funktionieren: Bilder je Modell, Sampler, Steps und CFG mit ihrer Bewertung. Ein
              Klick zeigt die Bilder im Katalog.
            </p>
            {generators.error && <p className="text-red-300">{generators.error}</p>}
            {!generators.data && !generators.error && <p className="text-neutral-400">lädt …</p>}
            {generators.data && generators.data.images === 0 && <p className="text-neutral-400">Keine Bilder mit Prompt.</p>}
            {generators.data && generators.data.images > 0 && (
              <div className="grid gap-4 md:grid-cols-2">
                {DIMENSIONS.map((d) => (
                  <SettingTable
                    key={d.key}
                    label={d.label}
                    rows={generators.data![d.key]}
                    onShow={(value) => show(settingFilter(d.key, value))}
                  />
                ))}
              </div>
            )}
          </>
        )}

        {section === "phrases" && (
          <>
            <p className="text-xs text-neutral-400">
              Phrasen der Prompts, die bei gut bewerteten Bildern (ab 4 Sternen) deutlich häufiger vorkommen als bei
              abgelehnten – und umgekehrt. Zahlen: bei guten / bei abgelehnten Bildern.
            </p>
            {phrases.error && <p className="text-red-300">{phrases.error}</p>}
            {!phrases.data && !phrases.error && <p className="text-neutral-400">lädt …</p>}
            {phrases.data && !phrases.data.ready && (
              <p className="rounded-lg border border-amber-900 bg-amber-950/40 p-3 text-amber-100">
                Zu wenige Beispiele: {formatCount(phrases.data.good)} gut bewertete und {formatCount(phrases.data.rejected)} abgelehnte Bilder
                mit Prompt. Gebraucht werden je mindestens {formatCount(phrases.data.needed)}.
              </p>
            )}
            {phrases.data?.ready && (
              <div className="flex flex-col gap-4 sm:flex-row">
                <PhraseList title="Eher bei guten Bildern" phrases={phrases.data.favoured} onShow={(p) => show({ prompt: phraseQuery(p) })} />
                <PhraseList title="Eher bei abgelehnten Bildern" phrases={phrases.data.avoided} onShow={(p) => show({ prompt: phraseQuery(p) })} />
              </div>
            )}
          </>
        )}

        {section === "fit" && (
          <>
            <p className="text-xs text-neutral-400">
              Bilder, deren Inhalt deutlich schlechter zu ihrem Prompt passt als üblich – verglichen mit den anderen Bildern
              desselben Prompts (oder allen). Oft misslungene Bilder; abgelehnte sind nicht dabei.
            </p>
            {fit.error && <p className="text-red-300">{fit.error}</p>}
            {!fit.data && !fit.error && <p className="text-neutral-400">vergleicht …</p>}
            {fit.data && (
              <>
                <p className="text-xs text-neutral-500">
                  {formatCount(fit.data.images)} Bilder mit Prompt verglichen
                  {fit.data.missing > 0 && <>, {formatCount(fit.data.missing)} noch nicht analysiert</>}.
                </p>
                {fit.data.missing > 0 && (
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <button
                      type="button"
                      onClick={analyse}
                      disabled={analysing !== null}
                      className="rounded-md border border-violet-700 px-3 py-1 text-violet-100 hover:bg-violet-900/50 disabled:opacity-50"
                    >
                      Fehlende analysieren
                    </button>
                    {analysing && <span className="text-neutral-400">{analysing}</span>}
                    {analysing && (
                      <button type="button" onClick={fit.reload} className="text-sky-300 hover:underline">
                        neu laden
                      </button>
                    )}
                  </div>
                )}
                {fit.data.poor_total === 0 ? (
                  <p className="text-neutral-400">Keine auffälligen Bilder.</p>
                ) : (
                  <>
                    <div className="flex items-center gap-3">
                      <span className="flex-1 text-xs text-neutral-300">{formatCount(fit.data.poor_total)} passen auffällig schlecht</span>
                      <button
                        type="button"
                        onClick={() => showFiles(fit.data!.poor.map((p) => p.path))}
                        className="rounded-md border border-violet-700 px-3 py-1.5 text-violet-100 hover:bg-violet-900/50"
                      >
                        {fit.data.poor_total > fit.data.poor.length
                          ? `die ${formatCount(fit.data.poor.length)} auffälligsten im Katalog zeigen`
                          : "im Katalog zeigen"}
                      </button>
                    </div>
                    <div className="grid grid-cols-[repeat(auto-fill,minmax(5.5rem,1fr))] gap-1.5">
                      {fit.data.poor.slice(0, SHOWN_FITS).map((p) => (
                        <button
                          key={p.id}
                          type="button"
                          onClick={() => showFiles([p.path])}
                          className="relative aspect-square overflow-hidden rounded border border-neutral-800 hover:border-violet-500"
                          title={`${p.path.split("/").pop()} – Passung ${p.fit.toFixed(3)}, z ${p.z.toFixed(1)}${p.group > 1 ? `, ${formatCount(p.group)} Bilder mit diesem Prompt` : ""}`}
                        >
                          <img src={catalogThumbnailUrl(p.id, 256)} alt={p.path.split("/").pop()} loading="lazy" className="size-full object-cover" />
                        </button>
                      ))}
                    </div>
                  </>
                )}
              </>
            )}
          </>
        )}

        {section === "coverage" && (
          <>
            <p className="text-xs text-neutral-400">
              Welche Phrasen sichtbar etwas bewirken: Zeigen Bilder mit der Phrase im Prompt sie deutlicher als Bilder ohne?
              Ohne Wirkung sind oft Füll- und Qualitätswörter – oder Motive, die ohnehin jedes Bild zeigt. Ein Zusammenhang,
              keine Ursache: Phrasen derselben Vorlage kommen meist zusammen vor.
            </p>
            {coverage.error && <p className="text-red-300">{coverage.error}</p>}
            {!coverage.data && !coverage.error && <p className="text-neutral-400">vergleicht …</p>}
            {coverage.data && (
              <>
                <p className="text-xs text-neutral-500">
                  {formatCount(coverage.data.images)} Bilder mit Prompt, {formatCount(coverage.data.judged)} Phrasen aus mindestens{" "}
                  {formatCount(coverage.data.min_texts)} Prompts beurteilt
                  {coverage.data.missing_images > 0 && <>, {formatCount(coverage.data.missing_images)} Bilder noch nicht analysiert</>}
                  {coverage.data.missing_phrases > 0 && <>, {formatCount(coverage.data.missing_phrases)} Phrasen noch nicht kodiert</>}.
                </p>
                {(coverage.data.missing_images > 0 || coverage.data.missing_phrases > 0) && (
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <button
                      type="button"
                      onClick={analyse}
                      disabled={analysing !== null}
                      className="rounded-md border border-violet-700 px-3 py-1 text-violet-100 hover:bg-violet-900/50 disabled:opacity-50"
                    >
                      Fehlende analysieren
                    </button>
                    {analysing && <span className="text-neutral-400">{analysing}</span>}
                    {analysing && (
                      <button type="button" onClick={coverage.reload} className="text-sky-300 hover:underline">
                        neu laden
                      </button>
                    )}
                  </div>
                )}
                <div className="flex flex-col gap-4 sm:flex-row">
                  <EffectList
                    title={`Ohne sichtbare Wirkung (unter +${coverage.data.no_effect.toFixed(1)})`}
                    effects={coverage.data.weakest}
                    onShow={(p) => show({ prompt: phraseQuery(p) })}
                  />
                  <EffectList
                    title="Deutlichste Wirkung"
                    effects={coverage.data.strongest}
                    onShow={(p) => show({ prompt: phraseQuery(p) })}
                  />
                </div>
                <h3 className="pt-2 text-xs font-semibold text-neutral-300">Varianten {"{a|b}"} und Bewertung</h3>
                {coverage.data.alternatives.length === 0 ? (
                  <p className="text-xs text-neutral-500">Keine Prompts mit Varianten (oder noch nicht analysiert).</p>
                ) : (
                  <>
                    <SettingTable
                      label="Variante"
                      rows={coverage.data.alternatives.map((a) => ({
                        value: a.phrase,
                        images: a.images,
                        rated: a.rated,
                        mean_rating: a.mean_rating,
                        good: a.good,
                        rejected: a.rejected,
                      }))}
                      onShow={(value) => {
                        const found = coverage.data!.alternatives.find((a) => a.phrase === value);
                        if (found) showFiles(found.paths);
                      }}
                    />
                    {coverage.data.unclear > 0 && (
                      <p className="text-xs text-neutral-500">
                        {formatCount(coverage.data.unclear)}-mal ist nicht eindeutig, welche Variante ein Bild zeigt.
                      </p>
                    )}
                  </>
                )}
              </>
            )}
          </>
        )}

        <div className="flex justify-end pt-1">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Schließen
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
