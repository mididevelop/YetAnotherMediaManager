/** The filters behind "Filter ▾" as removable chips, free of React and the DOM. */

import { describeShotRange, SHOT_SETTINGS } from "../../camera.ts";
import { describeSizeRange } from "../../fileSize.ts";
import { generatorParts } from "../../generator.ts";
import type { Filters } from "../../types";
import { MISSING, PRESENCE, REJECT_MODES, rejectMode, SUGGESTION_PRESENCE } from "./options.ts";

/** `YYYY-MM-DD` as a German date. */
const germanDate = (value: string) => value.split("-").reverse().join(".");

export interface Chip {
  key: string;
  label: string;
  title?: string;
  clear: Partial<Filters>;
}

/** The filters behind "Filter ▾" that differ from the default, as removable chips. */
export function moreChips(filters: Filters): Chip[] {
  const chips: Chip[] = [];
  const reject = rejectMode(filters);
  if (reject !== "hide") {
    chips.push({
      key: "rejected",
      label: REJECT_MODES.find((m) => m.value === reject)!.label,
      clear: { rejected: false, rejectedOnly: false },
    });
  }
  if (filters.missing !== "hide") {
    chips.push({
      key: "missing",
      label: MISSING.find((m) => m.value === filters.missing)!.label,
      clear: { missing: "hide" },
    });
  }
  if (filters.media !== "all") {
    chips.push({
      key: "media",
      label: { image: "nur Bilder", video: "▶ nur Videos", pdf: "nur PDFs", raw: "nur RAW", convert: "Videos zum Umwandeln" }[filters.media],
      clear: { media: "all" },
    });
  }
  if (filters.extension) {
    chips.push({ key: "extension", label: `.${filters.extension}`, clear: { extension: "" } });
  }
  const size = describeSizeRange(filters);
  if (size) chips.push({ key: "size", label: `Größe ${size}`, clear: { sizeFrom: null, sizeTo: null } });
  if (filters.damaged) chips.push({ key: "damaged", label: "⚠ nur beschädigte", clear: { damaged: false } });
  if (filters.variants) chips.push({ key: "variants", label: "≠ nur Varianten", clear: { variants: false } });
  if (filters.takenFrom || filters.takenTo) {
    const from = filters.takenFrom ? germanDate(filters.takenFrom) : "…";
    const to = filters.takenTo ? germanDate(filters.takenTo) : "…";
    chips.push({ key: "date", label: `📅 ${from} – ${to}`, clear: { takenFrom: "", takenTo: "" } });
  }
  if (filters.camera) chips.push({ key: "camera", label: `📷 ${filters.camera}`, clear: { camera: null } });
  if (filters.lens) chips.push({ key: "lens", label: `◎ ${filters.lens}`, clear: { lens: null } });
  for (const setting of SHOT_SETTINGS) {
    const range = describeShotRange(setting, filters);
    if (range) {
      chips.push({ key: setting.key, label: `${setting.label} ${range}`, clear: { [setting.from]: null, [setting.to]: null } });
    }
  }
  if (filters.prompt.trim()) {
    chips.push({ key: "prompt", label: `Prompt enthält „${filters.prompt.trim()}“`, clear: { prompt: "" } });
  }
  chips.push(...generatorParts(filters));
  if (filters.hasPrompt !== "any") {
    chips.push({
      key: "hasPrompt",
      label: PRESENCE.find((m) => m.value === filters.hasPrompt)!.label,
      clear: { hasPrompt: "any" },
    });
  }
  if (filters.hasSuggestion !== "any") {
    chips.push({
      key: "hasSuggestion",
      label: SUGGESTION_PRESENCE.find((m) => m.value === filters.hasSuggestion)!.label,
      clear: { hasSuggestion: "any" },
    });
  }
  return chips;
}
