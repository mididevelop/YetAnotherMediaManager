import { useCallback, useEffect, useState } from "react";
import { captionApi, promptApi } from "../api";
import type { PromptSuggestion, PromptTarget } from "../types";
import { PROMPT_LABELS } from "./labels";
import { CopyButton } from "./PromptParts";

const TARGETS: { id: PromptTarget; label: string; hint: string }[] = [
  { id: "sdxl", label: "SDXL", hint: "Stichworte, Negativ-Prompt bleibt getrennt" },
  { id: "midjourney", label: "Midjourney", hint: "Fließtext mit --ar und --no" },
  { id: "flux", label: "Flux", hint: "Fließtext in ganzen Sätzen, ohne Negativ-Prompt" },
];
const PHASES: Record<string, string> = {
  queued: "wartet …",
  loading: "Modell lädt …",
  converting: "schreibt um …",
};

interface Props {
  imageId: number;
  /** A proposal was added or discarded (the tile shows which exist). */
  onChanged?: () => void;
}

/** Prompt converted for other generators: saved as proposals beside the image. */
export function PromptSuggestions({ imageId, onChanged }: Props) {
  const [items, setItems] = useState<PromptSuggestion[]>([]);
  const [available, setAvailable] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    promptApi
      .suggestions(imageId)
      .then(setItems)
      .catch((e: Error) => setError(e.message));
  }, [imageId]);

  useEffect(() => {
    setItems([]);
    setBusy(null);
    setError(null);
    load();
  }, [load]);

  useEffect(() => {
    captionApi
      .status()
      .then((s) => setAvailable(s.available))
      .catch(() => setAvailable(false));
  }, []);

  async function convert(target: PromptTarget) {
    setError(null);
    setBusy("queued");
    try {
      let job = await captionApi.convertPrompt(imageId, [target]);
      while (job.status === "queued" || job.status === "running") {
        setBusy(job.phase);
        await new Promise((r) => setTimeout(r, 1500));
        job = await captionApi.conversion(job.id);
      }
      if (job.status !== "done") setError(job.error ?? "Umwandlung fehlgeschlagen");
      load();
      onChanged?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function discard(id: number) {
    try {
      await promptApi.discardSuggestion(id);
      setItems((list) => list.filter((s) => s.id !== id));
      onChanged?.();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="flex flex-col gap-2 border-t border-neutral-800 pt-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium uppercase tracking-wide text-neutral-500">Umwandeln für</span>
        {TARGETS.map((t) => (
          <button
            key={t.id}
            type="button"
            disabled={busy !== null || !available}
            onClick={() => void convert(t.id)}
            title={available ? t.hint : "Das Sprachmodell fehlt (uv sync --extra clip)"}
            className="rounded-md border border-violet-700 px-2 py-0.5 text-xs text-violet-200 hover:bg-violet-900/50 disabled:border-neutral-700 disabled:text-neutral-500"
          >
            {PROMPT_LABELS[t.id]}
          </button>
        ))}
        {busy && <span className="text-xs text-neutral-400">{PHASES[busy] ?? "…"}</span>}
      </div>
      {error && <p className="text-xs text-red-300">{error}</p>}
      {items.map((s) => (
        <div key={s.id} className="flex flex-col gap-1 rounded-md border border-neutral-800 p-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-violet-300">Vorschlag {PROMPT_LABELS[s.target]}</span>
            <CopyButton text={s.text} />
            {s.negative && <CopyButton text={s.negative} label="Negativ kopieren" />}
            <button
              type="button"
              onClick={() => void discard(s.id)}
              className="ml-auto rounded-md border border-neutral-700 px-2 py-0.5 text-xs text-neutral-300 hover:bg-neutral-800"
              title="Vorschlag verwerfen (der Original-Prompt bleibt)"
            >
              ✕ Verwerfen
            </button>
          </div>
          <p className="whitespace-pre-wrap text-neutral-100">{s.text}</p>
          {s.negative && (
            <p className="text-neutral-400">
              <span className="text-xs font-medium uppercase tracking-wide text-neutral-500">Negativ </span>
              {s.negative}
            </p>
          )}
          {(s.notes || s.model) && (
            <p className="text-xs text-neutral-500">
              {[s.notes, s.model && `Modell: ${s.model}`].filter(Boolean).join(" · ")}
            </p>
          )}
        </div>
      ))}
    </div>
  );
}
