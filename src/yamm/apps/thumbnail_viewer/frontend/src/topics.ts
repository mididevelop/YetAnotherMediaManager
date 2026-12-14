/** Which images the topics are made of ("Grundlage") and which need a name, free of React and the DOM. */

import { ANY_RATING, DEFAULT_FILTERS, type Filters, type Topic } from "./types/index.ts";

/** All images, only untagged ones, those from a rating on, or the filter of the catalog. */
export type TopicBasis = "all" | "untagged" | `rated:${1 | 2 | 3 | 4 | 5}` | "filter";

export const TOPIC_BASES: { value: TopicBasis; label: string }[] = [
  { value: "all", label: "alle Bilder" },
  { value: "untagged", label: "nur ungetaggte" },
  { value: "rated:1", label: "ab ★ 1" },
  { value: "rated:2", label: "ab ★ 2" },
  { value: "rated:3", label: "ab ★ 3" },
  { value: "rated:4", label: "ab ★ 4" },
  { value: "rated:5", label: "nur ★ 5" },
  { value: "filter", label: "aktueller Katalogfilter" },
];

/** Whether the catalog filter names its images (a ranking by likeness does not). */
export function usableAsBasis(filters: Filters): boolean {
  return !filters.similarTo && !filters.contentLike && !filters.content.trim();
}

/** The filter selecting the images of `basis`; rejected ones only if the catalog filter has them. */
export function topicFilter(basis: TopicBasis, filters: Filters): Filters {
  if (basis === "filter") return { ...filters, stackSeries: false };
  const all: Filters = { ...DEFAULT_FILTERS, ...ANY_RATING, stackSeries: false };
  if (basis === "untagged") return { ...all, untagged: true };
  return basis === "all" ? all : { ...all, minRating: Number(basis.slice("rated:".length)) };
}

/** Whether a topic is only numbered and has no suggested names yet. */
export function needsName(topic: Topic): boolean {
  return !topic.renamed && !topic.suggestions.length && /^Thema \d+$/.test(topic.name);
}
