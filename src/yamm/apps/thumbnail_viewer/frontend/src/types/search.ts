/** Search by content, similar images, duplicates, tag suggestions, taste and topics. */

import type { FileInfo } from "@yamm/ui";
import type { Filters } from "./filters.ts";
import type { CatalogImage } from "./image.ts";

/** One page of catalog images matching a description or an image's content, nearest first. */
export interface SemanticPage {
  /** the search text (empty when searching by `source`) */
  query: string;
  /** the image whose content is searched */
  source: CatalogImage | null;
  /** false: `source` is not analysed yet */
  indexed: boolean;
  /** analysed images matching the filter (all can be paged through) */
  total: number;
  offset: number;
  images: CatalogImage[];
  /** catalog images analysed for this search (only these can be found) */
  analysed: number;
  /** an analysis is queued or running */
  analysing: boolean;
}

/** Catalog images similar to `source`, nearest first. */
export interface SimilarPage {
  source: CatalogImage;
  /** False: the source has not been analysed by a duplicate scan yet. */
  indexed: boolean;
  max_distance: number;
  images: CatalogImage[];
}

/** What a duplicate scan compares: the catalog filter (without its folder) in the chosen folders. */
export interface DuplicateScope {
  filters: Filters;
  /** catalog folders to compare (empty: all); images of all of them are compared with each other */
  folders: string[];
  /** include the sub-folders of `folders` */
  recursive: boolean;
}

/** A file of a duplicate group with its catalog image. */
export interface DuplicateFile extends FileInfo {
  image_id: number;
}

/** What makes images duplicates: the content, the file name, or the name without extension. */
export type ScanMatch = "content" | "name" | "stem";

export interface ScanResult {
  /** Description of the scanned images. */
  scope: string;
  image_count: number;
  /** Groups sorted best-to-keep first (most pixels, then largest file). */
  groups: DuplicateFile[][];
  /** Newly computed embeddings (stored ones are reused). */
  encoded: number;
  match?: ScanMatch;
  /** Pairs left out because their images are variants of each other. */
  variant_pairs?: number;
}

/** Outcome of an analysis job (embeddings only, no comparison). */
export interface AnalysisResult {
  images: number;
  reused: number;
  encoded: number;
  unreadable: number;
}

/** Statistics of the duplicate finder. */
export interface DuplicateStats {
  /** stored analyses (embeddings) */
  embeddings: number;
  /** catalog images without an analysis */
  unanalysed: number;
  /** images can be analysed (the server has the ML extra) */
  available: boolean;
}

/** An image that fits its prompt clearly worse than usual. */
export interface PoorFit {
  id: number;
  path: string;
  /** cosine similarity of image and prompt */
  fit: number;
  /** robust z-score against the images of its prompt (or all), negative */
  z: number;
  /** analysed images of its prompt text */
  group: number;
}

/** How well the catalog's images fit their prompts. */
export interface PromptFit {
  images: number;
  /** images with a prompt still to analyse */
  missing: number;
  poor: PoorFit[];
  poor_total: number;
}

export type CoverageVerdict = "clear" | "weaker" | "neutral" | "chosen" | "not_chosen" | "unclear" | "technical" | "wildcard";

/** A piece of a prompt and what the image says about it. */
export interface CoveragePiece {
  /** characters `start`–`end` of the coverage's text */
  start: number;
  end: number;
  phrase: string;
  kind: "phrase" | "variant" | "technical" | "wildcard";
  /** variant group (variants only) */
  group: number | null;
  verdict: CoverageVerdict;
  /** z-score against the catalog */
  z: number | null;
  /** robust z-score among the images of the prompt text */
  peer_z: number | null;
}

/** Which parts of its prompt an image shows. */
export interface PromptCoverage {
  image_id: number;
  /** the text the pieces point into (the prompt's main part, else all of it) */
  text: string;
  /** image and phrases are analysed (else every piece is neutral) */
  analysed: boolean;
  /** analysed images of the prompt text, the image included */
  group: number;
  pieces: CoveragePiece[];
}

/** The alternatives an image of a prompt text shows. */
export interface VariantImage {
  id: number;
  path: string;
  rating: number;
  rejected: boolean;
  /** per variant group the index of the alternative shown; null: unclear */
  chosen: (number | null)[];
}

/** Which alternative of each variant group `{a|b}` the images of a prompt show. */
export interface PromptVariants {
  /** per variant group its alternatives as written in the prompt */
  groups: string[][];
  /** every alternative is analysed (else nothing is chosen) */
  analysed: boolean;
  images: VariantImage[];
}

/** How much more the images of a phrase's prompts show it than the others. */
export interface PhraseEffect {
  phrase: string;
  /** difference of the mean similarities, in standard deviations */
  effect: number;
  images: number;
  texts: number;
}

/** An alternative of the variant groups and the images showing it. */
export interface AlternativeStats {
  phrase: string;
  images: number;
  rated: number;
  mean_rating: number | null;
  good: number;
  rejected: number;
  /** its files (at most 1000) */
  paths: string[];
}

/** The prompt coverage of the catalog. */
export interface CoverageReport {
  images: number;
  missing_images: number;
  missing_phrases: number;
  judged: number;
  min_texts: number;
  no_effect: number;
  weakest: PhraseEffect[];
  strongest: PhraseEffect[];
  alternatives: AlternativeStats[];
  unclear: number;
}

/** How much of the catalog the search by content knows. */
export interface TagSuggestion {
  id: number;
  path: string;
  /** weighted share of the similar tagged images carrying the tag (0..1) */
  similar: number | null;
  /** how clearly the tag name matches the image content (z-score, from 2 on) */
  content: number | null;
  /** the vision-language model chose the tag */
  vlm: boolean;
  /** the word of the tag (its name or a synonym) found in the image's prompt */
  prompt: string | null;
  /** the words of the tag (its name or a synonym) found in the image's file name */
  file?: string | null;
}

export interface TagSuggestions {
  suggestions: TagSuggestion[];
  /** images the suggestions are made for (the first ones of a big selection) */
  images: number;
  /** of those, images analysed for the search by content */
  analysed: number;
  /** the tag names were compared with the content (model available) */
  content: boolean;
}

/** Tag suggestions for each image on its own (tagging many images at once). */
export interface ImageTagSuggestions {
  /** analysed image id -> its suggestions, best first (unanalysed images are missing) */
  images: Record<string, TagSuggestion[]>;
  /** the tag names were compared with the content (model available) */
  content: boolean;
}

export interface SearchStats {
  /** catalog images analysed for the search by content */
  analysed: number;
  /** catalog images (file present) still to analyse */
  unanalysed: number;
  /** images can be analysed (the server has the clip extra) */
  available: boolean;
  /** the model's Hugging Face id */
  model: string;
}

/** Live state of a duplicate scan or an analysis. */
export interface ScanProgress {
  phase: "queued" | "loading" | "checking" | "encoding" | "comparing" | "prompts" | "done";
  total: number;
  /** files whose stored analysis is still current */
  reused: number;
  to_encode: number;
  encoded: number;
  unreadable: number;
  eta_seconds: number | null;
}

export interface DuplicateJob {
  id: string;
  /** a scan compares images, an analysis only stores their embeddings (for the
   * similar-image search or, `clip_analysis`, the search by content) */
  kind: "duplicate_scan" | "duplicate_analysis" | "clip_analysis";
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  progress: ScanProgress | null;
  /** queued or running and can still be cancelled */
  cancellable: boolean;
  params: Record<string, unknown>;
  /** what a scan compares, e.g. "Katalog: /pics · ★ ≥ 3" (as the server describes it) */
  scope: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  result: ScanResult | AnalysisResult | null;
}

/** An unrated image and the probability that you like it. */
export interface TasteImage {
  id: number;
  path: string;
  probability: number;
}

/** What the taste profile (learnt from ratings and rejects) finds among unrated images. */
export interface Taste {
  ready: boolean;
  liked: number;
  rejected: number;
  /** examples of each kind needed */
  needed: number;
  unrated: number;
  /** quality on held-out examples */
  accuracy: number | null;
  auc: number | null;
  rejects: TasteImage[];
  favorites: TasteImage[];
  rejects_total: number;
  favorites_total: number;
}

/** Images of a series that look unlike the rest of it. */
export interface SeriesOutliers {
  /** images of the series with a vector (at least 4 are needed) */
  analysed: number;
  images: number;
  outliers: { id: number; path: string; distance: number }[];
}

/** A topic: images with alike content (a cluster of their SigLIP vectors). */
export interface Topic {
  id: number;
  name: string;
  size: number;
  cover_id: number | null;
  created_at: string;
  /** the name was given by hand (a rebuild keeps it for the topic with mostly its images) */
  renamed: boolean;
  /** names the image model proposed, best first */
  suggestions: string[];
}

export interface Topics {
  clusters: Topic[];
  /** analysed images with a present file (what a rebuild clusters) */
  analysed: number;
}
