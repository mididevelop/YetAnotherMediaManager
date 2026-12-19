/**
 * What goes with a converted prompt (`specs/prompt-konvertierung.md` 8), free of React.
 *
 * The proposal's `details` carry CLIP tokens, proposed SDXL values and the content words
 * the text lost; the notes say the same in German and are shown without the parts the
 * marks already show.
 */
import type { PromptSuggestionDetails } from "./types";

/** Tokens CLIP reads in one chunk. */
export const CLIP_CHUNK = 75;

export type TokenLevel = "fits" | "breaks" | "long";

/** How an SDXL prompt of `tokens` fits CLIP: one chunk, two, or more (the rest barely acts). */
export function tokenLevel(tokens: number): TokenLevel {
  if (tokens <= CLIP_CHUNK) return "fits";
  return tokens <= 2 * CLIP_CHUNK ? "breaks" : "long";
}

type Generator = NonNullable<PromptSuggestionDetails["generator"]>;

/** German decimal comma, no trailing zeros (6 → "6", 3.5 → "3,5"). */
function number(value: number): string {
  return String(value).replace(".", ",");
}

/** The proposed values for display: "1216 × 832 · CFG 6 · 30 Steps · DPM++ 2M Karras". */
export function generatorLine(g: Generator): string {
  const size = g.width && g.height ? [`${g.width} × ${g.height}`] : [];
  return [...size, `CFG ${number(g.cfg)}`, `${g.steps} Steps`, g.sampler].join(" · ");
}

/** The proposed values to paste, like the parameter line of Automatic1111. */
export function generatorParameters(g: Generator): string {
  const size = g.width && g.height ? [`Size: ${g.width}x${g.height}`] : [];
  return [`Steps: ${g.steps}`, `Sampler: ${g.sampler}`, `CFG scale: ${g.cfg}`, ...size].join(", ");
}

/** Notes without the sentences the marks show already ("Fehlt: …", "Ohne Modell …"). */
export function otherNotes(notes: string | null, details: PromptSuggestionDetails | null | undefined): string | null {
  if (!notes || !details) return notes;
  const kept = notes
    .split(/(?<=[.?!])\s+/)
    .filter((sentence) => {
      if (sentence.startsWith("Fehlt:")) return !details.missing?.length;
      if (sentence.startsWith("Mängel")) return !details.flaws?.length;
      if (sentence.startsWith("Neu gezogen")) return !details.retried;
      return !(sentence.startsWith("Ohne Modell übernommen") && details.path === "mechanical");
    })
    .join(" ")
    .trim();
  return kept || null;
}
