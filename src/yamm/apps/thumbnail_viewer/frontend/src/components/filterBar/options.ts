/** The choices offered by the filter bar, free of React and the DOM. */

import type { Filters, MissingMode, PromptPresence, RatingOp, SortOrder } from "../../types";

export const ORDERS: { value: SortOrder; label: string; short: string }[] = [
  { value: "taken_desc", label: "Neueste zuerst", short: "Neueste" },
  { value: "taken", label: "Älteste zuerst", short: "Älteste" },
  { value: "rating", label: "Beste Bewertung", short: "★ Beste" },
  { value: "size", label: "Größte Dateien zuerst", short: "Größte" },
  { value: "name", label: "Ordner / Name", short: "Name" },
];
/** Offered first while an album is shown. */
export const ALBUM_ORDER: { value: SortOrder; label: string; short: string } = {
  value: "album",
  label: "Reihenfolge des Albums",
  short: "Album",
};

/** File name extensions offered by the extension filter: videos, GIF, PDF and PSD. */
export const EXTENSIONS = ["avi", "flv", "gif", "m4v", "mkv", "mov", "mp4", "mpeg", "mpg", "pdf", "psd", "webm", "wmv"];

export const MISSING: { value: MissingMode; label: string; short: string }[] = [
  { value: "hide", label: "fehlende ausblenden", short: "ausblenden" },
  { value: "show", label: "fehlende zeigen", short: "zeigen" },
  { value: "only", label: "nur fehlende", short: "nur" },
];

export const PRESENCE: { value: PromptPresence; label: string; short: string }[] = [
  { value: "any", label: "mit & ohne Prompt", short: "egal" },
  { value: "yes", label: "nur mit Prompt", short: "mit" },
  { value: "no", label: "nur ohne Prompt", short: "ohne" },
];
export const SUGGESTION_PRESENCE: { value: PromptPresence; label: string; short: string }[] = [
  { value: "any", label: "mit & ohne ⇄ Alternative", short: "egal" },
  { value: "yes", label: "nur mit ⇄ alternativem Prompt", short: "mit" },
  { value: "no", label: "nur ohne ⇄ alternativen Prompt", short: "ohne" },
];

export const RATING_OPS: { value: RatingOp; label: string; title: string }[] = [
  { value: "ge", label: "ab", title: "mindestens so viele Sterne" },
  { value: "eq", label: "genau", title: "genau so viele Sterne (0 = unbewertet)" },
  { value: "le", label: "bis", title: "höchstens so viele Sterne" },
];

export type RejectMode = "hide" | "show" | "only";

export const REJECT_MODES: { value: RejectMode; label: string; short: string }[] = [
  { value: "hide", label: "abgelehnte ausblenden", short: "ausblenden" },
  { value: "show", label: "abgelehnte zeigen", short: "zeigen" },
  { value: "only", label: "nur abgelehnte", short: "nur" },
];

export const rejectMode = (f: Filters): RejectMode => (f.rejectedOnly ? "only" : f.rejected ? "show" : "hide");

export const selectClass = (changed: boolean, extra = "") =>
  `rounded-md border bg-neutral-950 px-2 py-1 text-xs ${changed ? "border-sky-600" : "border-neutral-700"} ${extra}`;
