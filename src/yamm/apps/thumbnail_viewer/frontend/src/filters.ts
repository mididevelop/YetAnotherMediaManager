import { COLOR_LABELS } from "./components/labels";
import { DEFAULT_FILTERS, type Filters } from "./types";

/** Filter fields that only make sense for the moment (not saved, not remembered). */
type Transient = "paths" | "similarTo" | "contentLike" | "series" | "cluster";

export type SavedFilters = Omit<Filters, Transient>;

/** The filter without its transient parts (similarity searches, duplicate group, series). */
export function savable(filters: Filters): SavedFilters {
  const { paths: _paths, similarTo: _similar, contentLike: _like, series: _series, cluster: _cluster, ...rest } = filters;
  return rest;
}

/** A stored filter applied on top of the defaults (older ones may lack newer fields). */
export function restore(saved: Partial<Filters>): Filters {
  return { ...DEFAULT_FILTERS, ...saved, paths: [], similarTo: null, contentLike: null, series: null, cluster: null };
}

/** Stable key of a filter: equal keys mean equal results. */
export function filterKey(filters: Partial<Filters>): string {
  const f = savable(restore(filters));
  const normalized = {
    ...f,
    tags: [...f.tags].sort(),
    colors: [...f.colors].sort(),
    prompt: f.prompt.trim(),
    filename: f.filename.trim(),
    content: f.content.trim(),
    // with fewer than two colors AND and OR mean the same
    colorMatch: f.colors.length > 1 ? f.colorMatch : "any",
  };
  return JSON.stringify(normalized, Object.keys(normalized).sort());
}

/** Whether the filter shows everything (only the sort order may differ). */
export function isUnfiltered(filters: Filters): boolean {
  return filterKey({ ...filters, order: DEFAULT_FILTERS.order }) === filterKey(DEFAULT_FILTERS);
}

const formatDay = (day: string) => day.split("-").reverse().join(".");

/** Short human description, e.g. "Beach + Caribbean · ★≥3 · 2025 · „fox“". */
export function describe(filters: Partial<Filters>): string {
  const f = restore(filters);
  const parts: string[] = [];
  if (f.folder) parts.push(`📁 ${f.folder.split("/").filter(Boolean).slice(-1)[0]}`);
  if (f.untagged) parts.push("ohne Tags");
  if (f.tags.length) parts.push(f.tags.map((t) => t.split("|").pop()).join(f.match === "all" ? " + " : " | "));
  if (f.ratingOp === "eq") parts.push(f.minRating ? `★=${f.minRating}` : "unbewertet");
  else if (f.ratingOp === "le") parts.push(`★≤${f.minRating}`);
  else if (f.minRating) parts.push(`★≥${f.minRating}`);
  if (f.colors.length) {
    parts.push(f.colors.map((c) => COLOR_LABELS[c]?.name ?? c).join(f.colorMatch === "all" ? "+" : "/"));
  }
  if (f.filename.trim()) parts.push(`Text „${f.filename.trim()}“`);
  if (f.content.trim()) parts.push(`Inhalt „${f.content.trim()}“`);
  if (f.camera) parts.push(`📷 ${f.camera}`);
  if (f.lens) parts.push(f.lens);
  if (f.takenFrom || f.takenTo) parts.push(`${f.takenFrom ? formatDay(f.takenFrom) : "…"}–${f.takenTo ? formatDay(f.takenTo) : "…"}`);
  if (f.prompt.trim()) parts.push(`„${f.prompt.trim()}“`);
  if (f.promptHash) parts.push(`Prompt: ${f.promptLabel ?? "…"}…`);
  if (f.hasPrompt !== "any") parts.push(f.hasPrompt === "yes" ? "mit Prompt" : "ohne Prompt");
  if (f.hasSuggestion !== "any") {
    parts.push(f.hasSuggestion === "yes" ? "mit alternativem Prompt" : "ohne alternativen Prompt");
  }
  if (f.rejectedOnly) parts.push("nur abgelehnte");
  else if (f.rejected) parts.push("inkl. abgelehnte");
  if (f.missing !== "hide") parts.push(f.missing === "only" ? "nur fehlende" : "inkl. fehlende");
  if (f.damaged) parts.push("nur beschädigte");
  if (f.media !== "all") parts.push({ image: "nur Bilder", video: "nur Videos", pdf: "nur PDFs" }[f.media]);
  if (f.extension) parts.push(`Endung .${f.extension}`);
  if (!f.stackSeries) parts.push("Serien einzeln");
  return parts.join(" · ") || "Alle Bilder";
}
