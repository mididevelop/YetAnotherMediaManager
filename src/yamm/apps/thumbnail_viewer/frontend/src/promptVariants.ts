/** The variants `{a|b}` of a prompt and how their images fare (`specs/prompt-abdeckung.md`). */

import type { PromptVariants } from "./types";

const VARIANT_GROUP = /\{[^{}]*\|[^{}]*\}/;

/** Whether a prompt text has a variant group `{a|b}`. */
export function hasVariants(text: string): boolean {
  return VARIANT_GROUP.test(text);
}

export interface AlternativeStats {
  text: string;
  /** images showing it */
  images: number;
  /** rated (from one star) and not rejected */
  rated: number;
  meanRating: number | null;
  rejected: number;
  paths: string[];
}

export interface GroupStats {
  alternatives: AlternativeStats[];
  /** images whose alternative is unclear (or not analysed) */
  unclear: number;
}

/** Per variant group: how many images show each alternative, their ratings and files. */
export function variantStats(variants: PromptVariants): GroupStats[] {
  return variants.groups.map((alternatives, g) => {
    const stats: AlternativeStats[] = alternatives.map((text) => ({
      text,
      images: 0,
      rated: 0,
      meanRating: null,
      rejected: 0,
      paths: [],
    }));
    let unclear = 0;
    const sums = alternatives.map(() => 0);
    for (const image of variants.images) {
      const chosen = image.chosen[g];
      if (chosen === null || chosen === undefined || !stats[chosen]) {
        unclear += 1;
        continue;
      }
      const s = stats[chosen];
      s.images += 1;
      s.paths.push(image.path);
      if (image.rejected) s.rejected += 1;
      else if (image.rating > 0) {
        s.rated += 1;
        sums[chosen] += image.rating;
      }
    }
    stats.forEach((s, i) => (s.meanRating = s.rated > 0 ? sums[i] / s.rated : null));
    return { alternatives: stats, unclear };
  });
}
