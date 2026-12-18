/** The coverage of a prompt as runs of text to colour (`specs/prompt-abdeckung.md`). */

import type { CoveragePiece, CoverageVerdict } from "./types";

export interface CoverageRun {
  text: string;
  /** the piece this run shows; null for the text between pieces */
  piece: CoveragePiece | null;
}

/** Cut `text` into runs: every piece and the text between them, in order. */
export function coverageRuns(text: string, pieces: CoveragePiece[]): CoverageRun[] {
  const runs: CoverageRun[] = [];
  let at = 0;
  for (const piece of [...pieces].sort((a, b) => a.start - b.start)) {
    if (piece.start < at || piece.end > text.length || piece.end <= piece.start) continue;
    if (piece.start > at) runs.push({ text: text.slice(at, piece.start), piece: null });
    runs.push({ text: text.slice(piece.start, piece.end), piece });
    at = piece.end;
  }
  if (at < text.length) runs.push({ text: text.slice(at), piece: null });
  return runs;
}

export const VERDICT_LABELS: Record<CoverageVerdict, string> = {
  clear: "deutlich zu sehen",
  weaker: "schwächer als bei den anderen Bildern dieses Prompts",
  neutral: "nicht eindeutig",
  chosen: "diese Variante zeigt das Bild",
  not_chosen: "andere Variante gezogen",
  unclear: "Variante nicht eindeutig",
  technical: "Technik- oder Qualitätsangabe, nicht prüfbar",
  wildcard: "Wildcard, Wert unbekannt",
};

export const VERDICT_CLASSES: Record<CoverageVerdict, string> = {
  clear: "rounded bg-emerald-900/50 text-emerald-200",
  weaker: "rounded bg-amber-900/60 text-amber-200",
  neutral: "",
  chosen: "rounded bg-sky-900/60 font-medium text-sky-200",
  not_chosen: "text-neutral-500 line-through",
  unclear: "underline decoration-dotted decoration-neutral-500",
  technical: "text-neutral-500",
  wildcard: "italic text-neutral-500",
};

/** Tooltip of a piece: what it means and its scores. */
export function verdictTitle(piece: CoveragePiece): string {
  const parts = [VERDICT_LABELS[piece.verdict]];
  if (piece.z !== null) parts.push(`z ${piece.z.toFixed(1)} gegen den Katalog`);
  if (piece.peer_z !== null) parts.push(`z ${piece.peer_z.toFixed(1)} gegen die Geschwister`);
  return parts.join(" · ");
}
