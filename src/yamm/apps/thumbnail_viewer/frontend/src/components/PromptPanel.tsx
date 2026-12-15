import { useEffect, useState } from "react";
import { promptApi } from "../api";
import { useFeature } from "../catalog";
import type { PromptDetail } from "../types";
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
        {detail.core}
        {detail.ending && <span className="text-neutral-400"> {detail.ending}</span>}
      </p>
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
