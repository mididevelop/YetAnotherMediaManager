import { useState } from "react";
import { promptApi } from "../api";
import { copyText } from "../clipboard";
import type { PromptParams } from "../types";

/** Short chips for the generation parameters that are set. */
export function ParamChips({ params }: { params: PromptParams }) {
  const chips: [string, string][] = [];
  if (params.seed !== null) chips.push(["Seed", String(params.seed)]);
  if (params.cfg_scale !== null) chips.push(["CFG", String(params.cfg_scale)]);
  if (params.steps !== null) chips.push(["Steps", String(params.steps)]);
  if (params.sampler) chips.push(["Sampler", params.sampler]);
  if (params.model) chips.push(["Modell", params.model]);
  if (params.width && params.height) chips.push(["Größe", `${params.width}×${params.height}`]);
  if (params.generated_at) chips.push(["Erstellt", new Date(params.generated_at).toLocaleString("de-DE")]);
  return (
    <span className="flex flex-wrap gap-1.5 text-xs">
      {chips.map(([label, value]) => (
        <span key={label} className="rounded bg-neutral-800 px-1.5 py-0.5 text-neutral-300">
          <span className="text-neutral-500">{label}</span> {value}
        </span>
      ))}
    </span>
  );
}

/** Copies `text`; shows a short confirmation. */
export function CopyButton({ text, label = "Kopieren" }: { text: string; label?: string }) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  async function copy() {
    try {
      await copyText(text);
      setState("done");
    } catch {
      setState("failed");
    }
    setTimeout(() => setState("idle"), 1500);
  }
  return (
    <button
      type="button"
      onClick={() => void copy()}
      className="rounded-md border border-neutral-700 px-2 py-0.5 text-xs text-neutral-200 hover:bg-neutral-800"
    >
      {state === "done" ? "✓ kopiert" : state === "failed" ? "✕ fehlgeschlagen" : `⧉ ${label}`}
    </button>
  );
}

interface FavoriteProps {
  hash: string;
  favorite: boolean;
  onChange: (favorite: boolean) => void;
}

/** Star toggling the favorite state of a prompt text. */
export function FavoriteButton({ hash, favorite, onChange }: FavoriteProps) {
  const [busy, setBusy] = useState(false);
  async function toggle() {
    setBusy(true);
    try {
      onChange((await promptApi.favorite(hash, !favorite)).favorite);
    } finally {
      setBusy(false);
    }
  }
  return (
    <button
      type="button"
      disabled={busy}
      onClick={() => void toggle()}
      aria-pressed={favorite}
      title={favorite ? "Aus den Favoriten entfernen" : "Als Favorit merken"}
      className={`text-lg leading-none ${favorite ? "text-amber-400" : "text-neutral-600 hover:text-neutral-300"}`}
    >
      {favorite ? "★" : "☆"}
    </button>
  );
}
