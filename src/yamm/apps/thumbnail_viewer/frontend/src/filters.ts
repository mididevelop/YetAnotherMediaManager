import { describeShotRange, SHOT_SETTINGS } from "./camera";
import { COLOR_LABELS } from "./components/labels";
import { describeSizeRange } from "./fileSize";
import { generatorParts } from "./generator";
import { ANY_RATING, DEFAULT_FILTERS, type Filters } from "./types";

/** Filter fields that only make sense for the moment (not saved, not remembered). */
type Transient = "paths" | "similarTo" | "contentLike" | "series" | "cluster" | "album" | "variantGroup";

export type SavedFilters = Omit<Filters, Transient>;

/** The filter without its transient parts (similarity searches, duplicate group, series, album). */
export function savable(filters: Filters): SavedFilters {
  const {
    paths: _paths,
    similarTo: _similar,
    contentLike: _like,
    series: _series,
    cluster: _cluster,
    album: _album,
    variantGroup: _variantGroup,
    ...rest
  } = filters;
  // without its album the order of an album means nothing
  return rest.order === "album" ? { ...rest, order: DEFAULT_FILTERS.order } : rest;
}

/** A stored filter applied on top of the defaults (older ones may lack newer fields). */
export function restore(saved: Partial<Filters>): Filters {
  return { ...DEFAULT_FILTERS, ...saved, paths: [], similarTo: null, contentLike: null, series: null, cluster: null, album: null, variantGroup: null };
}

/** Stable key of a filter: equal keys mean equal results. */
export function filterKey(filters: Partial<Filters>): string {
  const f = savable(restore(filters));
  const normalized = {
    ...f,
    tags: [...f.tags].sort(),
    excludeTags: [...f.excludeTags].sort(),
    artists: [...f.artists].sort(),
    works: [...f.works].sort(),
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

/**
 * Everything in the filter's catalog folder (any rating, rejected and missing ones too), or
 * `null` when no folder is shown or nothing of it can be filtered away. Its count tells how
 * many images of the folder the filter hides.
 */
export function wholeFolder(filters: Filters): Filters | null {
  if (!filters.folder || filters.series || filters.cluster || filters.album || filters.variantGroup || filters.similarTo || filters.paths.length) return null;
  const all: Filters = {
    ...DEFAULT_FILTERS,
    ...ANY_RATING,
    folder: filters.folder,
    order: filters.order,
    stackSeries: filters.stackSeries,
    rejected: true,
    missing: "show",
  };
  return filterKey(all) === filterKey(filters) ? null : all;
}

/** The name of an artist tag: `artist|Ann` → `Ann`. */
export const artistName = (path: string) => path.slice(path.indexOf("|") + 1);

/** The name of a work or character tag: `Final Fantasy|Tifa` → `Tifa`. */
export const workName = (path: string) => path.slice(path.lastIndexOf("|") + 1);

const formatDay = (day: string) => day.split("-").reverse().join(".");

/** Short human description, e.g. "Beach + Caribbean · ★≥3 · 2025 · „fox“". */
export function describe(filters: Partial<Filters>): string {
  const f = restore(filters);
  const parts: string[] = [];
  if (f.folder) parts.push(`📁 ${f.folder.split("/").filter(Boolean).slice(-1)[0]}`);
  if (f.artists.length) parts.push(`🎨 ${f.artists.map(artistName).join(" | ")}`);
  if (f.works.length) parts.push(`📚 ${f.works.map(workName).join(" | ")}`);
  if (f.untagged) parts.push("ohne Tags");
  if (f.tags.length) parts.push(f.tags.map((t) => t.split("|").pop()).join(f.match === "all" ? " + " : " | "));
  if (f.excludeTags.length && !f.untagged) parts.push(f.excludeTags.map((t) => `−${t.split("|").pop()}`).join(" "));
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
  for (const setting of SHOT_SETTINGS) {
    const range = describeShotRange(setting, f);
    if (range) parts.push(`${setting.label} ${range}`);
  }
  if (f.takenFrom || f.takenTo) parts.push(`${f.takenFrom ? formatDay(f.takenFrom) : "…"}–${f.takenTo ? formatDay(f.takenTo) : "…"}`);
  if (f.prompt.trim()) parts.push(`„${f.prompt.trim()}“`);
  if (f.promptHash) parts.push(`Prompt: ${f.promptLabel ?? "…"}…`);
  if (f.hasPrompt !== "any") parts.push(f.hasPrompt === "yes" ? "mit Prompt" : "ohne Prompt");
  parts.push(...generatorParts(f).map((p) => p.label));
  if (f.hasSuggestion !== "any") {
    parts.push(f.hasSuggestion === "yes" ? "mit alternativem Prompt" : "ohne alternativen Prompt");
  }
  if (f.rejectedOnly) parts.push("nur abgelehnte");
  else if (f.rejected) parts.push("inkl. abgelehnte");
  if (f.missing !== "hide") parts.push(f.missing === "only" ? "nur fehlende" : "inkl. fehlende");
  if (f.damaged) parts.push("nur beschädigte");
  if (f.variants) parts.push("nur Varianten");
  if (f.media !== "all") parts.push({ image: "nur Bilder", video: "nur Videos", pdf: "nur PDFs", raw: "nur RAW", convert: "Videos zum Umwandeln" }[f.media]);
  if (f.extension) parts.push(`Endung .${f.extension}`);
  const size = describeSizeRange(f);
  if (size) parts.push(`Dateigröße ${size}`);
  if (!f.stackSeries) parts.push("Serien einzeln");
  return parts.join(" · ") || "Alle Bilder";
}
