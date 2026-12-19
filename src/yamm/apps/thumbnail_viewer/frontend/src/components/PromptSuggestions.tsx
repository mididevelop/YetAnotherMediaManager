import { useCallback, useEffect, useState } from "react";
import { captionApi, promptApi } from "../api";
import { generatorLine, generatorParameters, otherNotes, tokenLevel, type TokenLevel } from "../promptSuggestion";
import type { PromptSuggestion, PromptTarget } from "../types";
import { PROMPT_LABELS } from "./labels";
import { CopyButton } from "./PromptParts";

const TARGETS: { id: PromptTarget; label: string; hint: string }[] = [
  { id: "sdxl", label: "SDXL", hint: "Stichworte mit Gewichten und LoRAs, Negativ-Prompt getrennt" },
  { id: "midjourney", label: "Midjourney", hint: "Fließtext mit --ar und --no" },
  { id: "flux", label: "Flux", hint: "Fließtext in ganzen Sätzen, ohne Negativ-Prompt" },
];
const TOKEN_STYLE: Record<TokenLevel, { className: string; title: string }> = {
  fits: { className: "text-neutral-400", title: "CLIP liest bis 75 Token in einem Abschnitt" },
  breaks: { className: "text-amber-400", title: "Mehr als 75 Token: zwei Abschnitte (BREAK)" },
  long: { className: "text-red-400", title: "Mehr als 150 Token: der Rest wirkt kaum" },
};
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
          <SuggestionDetails suggestion={s} />
          {(otherNotes(s.notes, s.details) || s.model) && (
            <p className="text-xs text-neutral-500">
              {[otherNotes(s.notes, s.details), s.model && `Modell: ${s.model}`].filter(Boolean).join(" · ")}
            </p>
          )}
        </div>
      ))}
    </div>
  );
}

/** Flaws, tokens, proposed generator values, "ohne Modell" and the content words lost. */
function SuggestionDetails({ suggestion }: { suggestion: PromptSuggestion }) {
  const d = suggestion.details;
  if (!d) return null;
  const tokens = d.tokens !== undefined ? TOKEN_STYLE[tokenLevel(d.tokens)] : null;
  const missing = d.missing ?? [];
  const flaws = d.flaws ?? [];
  if (!tokens && !d.generator && d.path !== "mechanical" && missing.length === 0 && !d.retried) {
    return null;
  }
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      {flaws.length > 0 && (
        <span
          className="rounded border border-amber-700 px-1.5 text-amber-300"
          title={
            d.retried
              ? "Auch die neu gezogene Antwort des Modells hat diese Mängel: besser von Hand nacharbeiten"
              : "Die Antwort des Modells hat diese Mängel: besser von Hand nacharbeiten"
          }
        >
          Mängel: {flaws.join(", ")}
        </span>
      )}
      {d.retried && flaws.length === 0 && (
        <span
          className="rounded border border-neutral-700 px-1.5 text-neutral-300"
          title="Die erste Antwort des Modells hatte Mängel; dies ist die neu gezogene"
        >
          neu gezogen
        </span>
      )}
      {d.path === "mechanical" && (
        <span
          className="rounded border border-neutral-700 px-1.5 text-neutral-300"
          title="Der Prompt war schon Stichworte: nur aufgeräumt, ohne Sprachmodell"
        >
          ohne Modell
        </span>
      )}
      {tokens && d.tokens !== undefined && (
        <span className={tokens.className} title={tokens.title}>
          {d.tokens} Token
        </span>
      )}
      {d.generator && (
        <>
          <span className="text-neutral-400" title="Vorgeschlagene Größe und Werte für SDXL">
            {generatorLine(d.generator)}
          </span>
          <CopyButton text={generatorParameters(d.generator)} label="Werte kopieren" />
        </>
      )}
      {missing.length > 0 && (
        <span className="flex flex-wrap items-center gap-1" title="Inhaltswörter des Originals, die der Vorschlag nicht enthält">
          <span className="text-neutral-500">Fehlt:</span>
          {missing.map((word) => (
            <span key={word} className="rounded bg-neutral-800 px-1.5 text-neutral-400">
              {word}
            </span>
          ))}
        </span>
      )}
    </div>
  );
}
