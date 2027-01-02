import { formatCount } from "@yamm/ui";
import { useEffect, useState } from "react";
import { captionApi } from "../api";
import type { CaptionField, CaptionJob, CaptionStatus } from "../types";
import { useFeature } from "../catalog";

interface Props {
  /** the images to describe */
  ids: number[];
  status: CaptionStatus;
  /** The run was started (`job`) or the dialog closed without (`null`). */
  onClose: (job: CaptionJob | null) => void;
}

/** seconds per image on a laptop CPU (Qwen3-VL 2B at 448 px), for the estimate */
const SECONDS_ON_CPU = 20;
/** the same on the GPU of the upscale agent (RX 5500 XT) */
const SECONDS_ON_GPU = 2;

function estimate(images: number, seconds: number): string {
  const minutes = Math.ceil((images * seconds) / 60);
  return minutes < 60 ? `ca. ${minutes} min` : `ca. ${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/**
 * Start writing titles and descriptions by the vision-language model: which fields,
 * whether existing texts are replaced, whether a linked prompt helps as a hint.
 */
export function CaptionDialog({ ids, status, onClose }: Props) {
  const [fields, setFields] = useState<Set<CaptionField>>(new Set(["title", "description"]));
  const [overwrite, setOverwrite] = useState(false);
  const [usePrompt, setUsePrompt] = useState(true);
  // the catalog type may offer no prompts: then there is no hint to give
  const prompts = useFeature("prompts");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose(null);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  function toggle(field: CaptionField) {
    setFields((current) => {
      const next = new Set(current);
      if (next.has(field)) next.delete(field);
      else next.add(field);
      return next;
    });
  }

  async function start() {
    setBusy(true);
    setError(null);
    try {
      onClose(await captionApi.start(ids, { fields: [...fields], overwrite, use_prompt: usePrompt && prompts }));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  async function proposeTags() {
    setBusy(true);
    setError(null);
    try {
      onClose(await captionApi.proposeTags(ids, overwrite));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-black/70 p-4"
      onClick={() => onClose(null)}
      role="dialog"
      aria-modal="true"
      aria-label="Bilder beschreiben"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex w-full max-w-lg flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">
          {ids.length === 1 ? "Bild" : `${formatCount(ids.length)} Bilder`} beschreiben lassen
        </h2>
        <p className="text-neutral-400">
          Ein Bildmodell ({status.model}) sieht sich jedes Bild an und schreibt {status.language === "de" ? "auf Deutsch" : "auf Englisch"}{" "}
          einen kurzen Titel und ein bis zwei Sätze. Es läuft im Hintergrund
          {status.agent
            ? `: auf der Grafikkarte des Upscale-Agenten etwa ${SECONDS_ON_GPU} s pro Bild (${estimate(ids.length, SECONDS_ON_GPU)}), auf dem Prozessor viel länger, wenn der Agent das Modell nicht hat oder nicht bereit ist`
            : ` auf dem Prozessor, etwa ${SECONDS_ON_CPU} s pro Bild (${estimate(ids.length, SECONDS_ON_CPU)})`}
          ; die Texte lassen sich danach unter „✎ Felder“ ändern.
        </p>
        <fieldset className="flex flex-col gap-1.5">
          <legend className="mb-1 text-neutral-300">Füllen</legend>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={fields.has("title")} onChange={() => toggle("title")} />
            Titel
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={fields.has("description")} onChange={() => toggle("description")} />
            Beschreibung
          </label>
        </fieldset>
        <label className="flex items-start gap-2">
          <input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} className="mt-0.5" />
          <span>
            Vorhandene Texte überschreiben
            <span className="block text-xs text-neutral-500">
              Sonst bekommen nur leere Felder einen Text; Bilder ohne leeres Feld werden übersprungen.
            </span>
          </span>
        </label>
        {prompts && <label className="flex items-start gap-2">
          <input type="checkbox" checked={usePrompt} onChange={(e) => setUsePrompt(e.target.checked)} className="mt-0.5" />
          <span>
            Prompt als Hinweis verwenden
            <span className="block text-xs text-neutral-500">
              Bei erzeugten Bildern mit verknüpftem Prompt bekommt das Modell den Prompt mit; beschrieben wird, was zu
              sehen ist.
            </span>
          </span>
        </label>}
        {error && <p className="text-red-300">{error}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={() => onClose(null)} className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Abbrechen
          </button>
          <button
            type="button"
            onClick={() => void proposeTags()}
            disabled={busy}
            title="Das Modell wählt aus den häufigsten Tags des Katalogs die passenden; sie erscheinen als Tag-Vorschläge (◆), vergeben wird nichts automatisch. „Vorhandene überschreiben“ ersetzt frühere Vorschläge."
            className="rounded-lg border border-violet-700 px-3 py-1.5 text-violet-100 hover:bg-violet-900/50 disabled:opacity-50"
          >
            ◆ Tags vom Bildmodell vorschlagen
          </button>
          <button
            type="button"
            onClick={() => void start()}
            disabled={busy || fields.size === 0}
            className="rounded-lg bg-violet-600 px-3 py-1.5 font-medium text-white hover:bg-violet-500 disabled:bg-neutral-800 disabled:text-neutral-500"
          >
            Beschreiben starten
          </button>
        </div>
      </div>
    </div>
  );
}
