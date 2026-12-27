/** Request bodies built from the UI's state, free of React and the DOM. */

import type { ExportTarget, Filters, TextFields } from "../types";

/** Start of the day after `day` (`YYYY-MM-DD`): the exclusive end of a date range. */
function dayAfter(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  const next = new Date(Date.UTC(y, m - 1, d + 1));
  return `${next.toISOString().slice(0, 10)}T00:00:00`;
}

/** Date range as `taken_from` (inclusive) / `taken_to` (exclusive) local times. */
export function dateRange(filters: Filters): { taken_from: string | null; taken_to: string | null } {
  return {
    taken_from: filters.takenFrom ? `${filters.takenFrom}T00:00:00` : null,
    taken_to: filters.takenTo ? dayAfter(filters.takenTo) : null,
  };
}

/** Every text field with its copied value ("" clears it), for an exact paste. */
export function exactTexts(texts: Partial<TextFields>): Record<string, string> {
  const keys: (keyof TextFields)[] = ["title", "description", "creator", "publisher", "rights", "notes"];
  return Object.fromEntries(keys.map((k) => [k, texts[k] ?? ""]));
}

/** The filter in the shape of the API's `FilterIn`. */
export function filterBody(filters: Filters) {
  return {
    tags: filters.tags,
    match: filters.match,
    children: filters.children,
    exclude_tags: filters.excludeTags,
    artists: filters.artists,
    works: filters.works,
    untagged: filters.untagged,
    min_rating: filters.minRating,
    rating_op: filters.ratingOp,
    rejected: filters.rejected,
    rejected_only: filters.rejectedOnly,
    colors: filters.colors,
    color_match: filters.colorMatch,
    filename: filters.filename.trim() || null,
    size_from: filters.sizeFrom,
    size_to: filters.sizeTo,
    folder: filters.folder,
    recursive: false,
    missing: filters.missing,
    damaged: filters.damaged,
    variants: filters.variants,
    media: filters.media === "all" ? null : filters.media,
    extension: filters.extension || null,
    prompt: filters.prompt.trim() || null,
    prompt_hash: filters.promptHash,
    has_prompt: filters.hasPrompt === "any" ? null : filters.hasPrompt === "yes",
    has_suggestion: filters.hasSuggestion === "any" ? null : filters.hasSuggestion === "yes",
    prompt_model: filters.promptModel,
    prompt_sampler: filters.promptSampler,
    steps_from: filters.stepsFrom,
    steps_to: filters.stepsTo,
    cfg_from: filters.cfgFrom,
    cfg_to: filters.cfgTo,
    paths: filters.paths,
    camera: filters.camera,
    lens: filters.lens,
    focal_from: filters.focalFrom,
    focal_to: filters.focalTo,
    aperture_from: filters.apertureFrom,
    aperture_to: filters.apertureTo,
    iso_from: filters.isoFrom,
    iso_to: filters.isoTo,
    exposure_from: filters.exposureFrom,
    exposure_to: filters.exposureTo,
    stack: filters.stackSeries,
    series_id: filters.series?.id ?? null,
    cluster_id: filters.cluster?.id ?? null,
    collection_id: filters.album?.id ?? null,
    variant_group_id: filters.variantGroup?.id ?? null,
    ...dateRange(filters),
  };
}

export function exportBody(target: ExportTarget) {
  return "filter" in target ? { filter: filterBody(target.filter) } : { image_ids: target.image_ids };
}
