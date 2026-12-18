import { useEffect, useState } from "react";
import { promptApi, searchApi } from "../api";
import { useFeature } from "../catalog";
import { coverageRuns, VERDICT_CLASSES, VERDICT_LABELS, verdictTitle } from "../promptCoverage";
import type { CoverageVerdict, PromptCoverage, PromptDetail } from "../types";
import { CopyButton, FavoriteButton, ParamChips } from "./PromptParts";
import { PromptSuggestions } from "./PromptSuggestions";

// details are immutable while the page is open (except the favorite flag)
const cache = new Map<number, PromptDetail>();

interface Props {
  promptId: number;
  /** The catalog image shown; converted prompts are saved beside it. */
  imageId: number;
  /** Show every catalog image generated from this prompt text. */
  onShowImages: (hash: string, label: string) => void;
  /** Converted prompts were added or discarded. */
  onSuggestionsChanged?: () => void;
}

/** The prompt of an image in the lightbox: text, negative prompt and parameters. */
export function PromptPanel({ promptId, imageId, onShowImages, onSuggestionsChanged }: Props) {
  const [detail, setDetail] = useState<PromptDetail | null>(() => cache.get(promptId) ?? null);
  const [error, setError] = useState<string | null>(null);
  // converted prompts come from the image model, hidden where the catalog type has none
  const captioner = useFeature("captioner");
  // which parts of the prompt the image shows (stays on while paging through images)
  const [coverageOn, setCoverageOn] = useState(false);
  const [coverage, setCoverage] = useState<PromptCoverage | null>(null);
  const [coverageNote, setCoverageNote] = useState<string | null>(null);
  const [coverageKey, setCoverageKey] = useState(0);

  useEffect(() => {
    setCoverage(null);
    setCoverageNote(null);
    if (!coverageOn) return;
    let current = true;
    searchApi
      .promptCoverage(imageId)
      .then((c) => current && setCoverage(c))
      .catch((e: Error) => current && setCoverageNote(e.message));
    return () => {
      current = false;
    };
  }, [coverageOn, imageId, promptId, coverageKey]);

  useEffect(() => {
    const cached = cache.get(promptId);
    setDetail(cached ?? null);
    setError(null);
    if (cached) return;
    let current = true;
    promptApi
      .get(promptId)
      .then((d) => {
        cache.set(promptId, d);
        if (current) setDetail(d);
      })
      .catch((e: Error) => current && setError(e.message));
    return () => {
      current = false;
    };
  }, [promptId]);

  if (error) return <p className="text-sm text-red-300">{error}</p>;
  if (!detail) return <p className="text-sm text-neutral-500">Prompt lädt …</p>;

  function setFavorite(favorite: boolean) {
    const next = { ...detail!, favorite };
    cache.set(promptId, next);
    setDetail(next);
  }

  return (
    <section aria-label="Prompt" className="mx-auto flex max-w-5xl flex-col gap-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium uppercase tracking-wide text-neutral-500">Prompt</span>
        <FavoriteButton hash={detail.effective_hash} favorite={detail.favorite} onChange={setFavorite} />
        <CopyButton text={detail.effective} />
        {detail.negative && <CopyButton text={detail.negative} label="Negativ kopieren" />}
        <button
          type="button"
          aria-pressed={coverageOn}
          onClick={() => setCoverageOn((on) => !on)}
          title="Welche Teile des Prompts das Bild zeigt (Inhaltssuche)"
          className={`rounded-md border px-2 py-0.5 text-xs ${coverageOn ? "border-sky-500 bg-sky-600/30 text-white" : "border-neutral-700 text-neutral-300 hover:bg-neutral-800"}`}
        >
          🔍 Abdeckung
        </button>
        {detail.images > 1 && (
          <button
            type="button"
            onClick={() => onShowImages(detail.effective_hash, detail.effective.slice(0, 40))}
            className="rounded-md border border-sky-800 px-2 py-0.5 text-xs text-sky-200 hover:bg-sky-900/50"
          >
            Alle {detail.images} Bilder mit diesem Prompt
          </button>
        )}
        <span className="ml-auto truncate font-mono text-xs text-neutral-600" title={detail.source_path}>
          {detail.source_path.split("/").pop()}
        </span>
      </div>
      <p className="whitespace-pre-wrap text-neutral-100">
        {detail.starter && <span className="text-neutral-400">{detail.starter} </span>}
        {coverage && coverage.text === detail.core ? <CoverageText coverage={coverage} /> : detail.core}
        {detail.ending && <span className="text-neutral-400"> {detail.ending}</span>}
      </p>
      {coverage && coverage.text !== detail.core && (
        <p className="whitespace-pre-wrap text-neutral-100">
          <CoverageText coverage={coverage} />
        </p>
      )}
      {coverageOn && (
        <CoverageNotes
          coverage={coverage}
          note={coverageNote}
          onAnalysed={(note) => setCoverageNote(note)}
          onReload={() => setCoverageKey((k) => k + 1)}
        />
      )}
      {detail.negative && (
        <p className="text-neutral-400">
          <span className="text-xs font-medium uppercase tracking-wide text-neutral-500">Negativ </span>
          {detail.negative}
        </p>
      )}
      <ParamChips params={detail} />
      {captioner && <PromptSuggestions imageId={imageId} onChanged={onSuggestionsChanged} />}
    </section>
  );
}

/** The prompt text with its pieces coloured by what the image shows of them. */
function CoverageText({ coverage }: { coverage: PromptCoverage }) {
  return (
    <>
      {coverageRuns(coverage.text, coverage.pieces).map((run, i) =>
        run.piece ? (
          <span key={i} title={verdictTitle(run.piece)} className={VERDICT_CLASSES[run.piece.verdict]}>
            {run.text}
          </span>
        ) : (
          <span key={i}>{run.text}</span>
        ),
      )}
    </>
  );
}

const LEGEND: CoverageVerdict[] = ["clear", "chosen", "not_chosen", "weaker", "technical", "wildcard"];

interface NotesProps {
  coverage: PromptCoverage | null;
  note: string | null;
  onAnalysed: (note: string) => void;
  onReload: () => void;
}

/** Legend, state of the analysis and hints below the coloured prompt. */
function CoverageNotes({ coverage, note, onAnalysed, onReload }: NotesProps) {
  if (!coverage) return <p className="text-xs text-neutral-500">{note ?? "Abdeckung lädt …"}</p>;
  function analyse() {
    searchApi
      .analyse()
      .then(() => onAnalysed("Die Analyse läuft im Hintergrund (⟳ oben); danach neu laden."))
      .catch((e: Error) => onAnalysed(e.message));
  }
  const used = new Set(coverage.pieces.map((p) => p.verdict));
  return (
    <div className="flex flex-col gap-1 text-xs text-neutral-400">
      {coverage.analysed ? (
        <p className="flex flex-wrap gap-x-3 gap-y-1">
          {LEGEND.filter((v) => used.has(v)).map((v) => (
            <span key={v} className={VERDICT_CLASSES[v]}>
              {VERDICT_LABELS[v]}
            </span>
          ))}
          <span className="text-neutral-500">
            {coverage.group >= 4
              ? `verglichen mit ${coverage.group - 1} anderen Bildern dieses Prompts und dem Katalog`
              : "verglichen mit dem Katalog; ohne Hervorhebung heißt nicht, dass es fehlt"}
          </span>
        </p>
      ) : (
        <p className="flex flex-wrap items-center gap-2">
          Bild oder Prompt-Phrasen sind noch nicht analysiert.
          <button
            type="button"
            onClick={analyse}
            className="rounded-md border border-neutral-700 px-2 py-0.5 text-neutral-300 hover:bg-neutral-800"
          >
            Fehlende analysieren
          </button>
          <button
            type="button"
            onClick={onReload}
            className="rounded-md border border-neutral-700 px-2 py-0.5 text-neutral-300 hover:bg-neutral-800"
          >
            Neu laden
          </button>
        </p>
      )}
      {note && <p>{note}</p>}
    </div>
  );
}
