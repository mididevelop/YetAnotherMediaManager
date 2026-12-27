/** The filter of the catalog view and its defaults. */

export type MissingMode = "hide" | "show" | "only";

/** Which files the catalog shows: all, only images, only videos or only PDFs. */
/** `convert`: videos a browser cannot play as they are (to be repacked or encoded). */
export type MediaFilter = "all" | "image" | "video" | "pdf" | "raw" | "convert";

/** `album`: the order of the shown album (only with `Filters.album`). */
export type SortOrder = "taken_desc" | "taken" | "rating" | "size" | "name" | "album";

export type RatingOp = "ge" | "eq" | "le";

export interface Filters {
  tags: string[];
  match: "all" | "any";
  children: boolean;
  /** Leave out images carrying any of these tags (with sub-tags if `children`). */
  excludeTags: string[];
  /** Images of any of these artists (`artist|<name>`, sub-tags included), ANDed with the rest. */
  artists: string[];
  /** Images of any of these works or characters (sub-tags included), ANDed with the rest. */
  works: string[];
  /** Only images without any tag (excludes `tags`). */
  untagged: boolean;
  /** Star value compared with `ratingOp` (`eq` with 0: unrated only). */
  minRating: number;
  ratingOp: RatingOp;
  /** Include rejected images. */
  rejected: boolean;
  /** Only rejected images (overrides `rejected`). */
  rejectedOnly: boolean;
  colors: number[];
  /** Images need all selected color labels instead of any. */
  colorMatch: "any" | "all";
  /** Part of the file name. */
  filename: string;
  /** Description of the image content (semantic search): ranks the filtered images. */
  content: string;
  /** Rank the filtered images by their content's likeness to this image instead. */
  contentLike: { id: number; name: string } | null;
  folder: string | null;
  order: SortOrder;
  missing: MissingMode;
  /** Only images whose file is truncated or unreadable. */
  damaged: boolean;
  /** Only images of a variant group or below a variant folder. */
  variants: boolean;
  /** Only images or only videos. */
  media: MediaFilter;
  /** Only files with this extension (`mkv`, without the dot); empty = all. */
  extension: string;
  /** Full-text search in the prompts. */
  prompt: string;
  /** Images whose prompt has exactly this text (see `promptLabel`). */
  promptHash: string | null;
  /** Start of that prompt text, shown in the filter chip. */
  promptLabel: string | null;
  hasPrompt: PromptPresence;
  /** With or without an alternative prompt (converted for SDXL, Midjourney, Flux). */
  hasSuggestion: PromptPresence;
  /** Generator settings of the prompt: exact model / sampler, steps and CFG ranges (null: open). */
  promptModel: string | null;
  promptSampler: string | null;
  stepsFrom: number | null;
  stepsTo: number | null;
  cfgFrom: number | null;
  cfgTo: number | null;
  /** Only these files (a duplicate group shown in the catalog). */
  paths: string[];
  /** Date range (`YYYY-MM-DD`, both days included); empty: open end. */
  takenFrom: string;
  takenTo: string;
  /** Exact camera model / lens. */
  camera: string | null;
  lens: string | null;
  /** Shot ranges, both bounds included (null: open): focal length (mm), f-number, ISO, exposure (s). */
  focalFrom: number | null;
  focalTo: number | null;
  apertureFrom: number | null;
  apertureTo: number | null;
  isoFrom: number | null;
  isoTo: number | null;
  exposureFrom: number | null;
  exposureTo: number | null;
  /** File size in bytes, both bounds included (null: open). */
  sizeFrom: number | null;
  sizeTo: number | null;
  /** Show images visually similar to this one instead of filtering. */
  similarTo: { id: number; name: string; folder: string } | null;
  /** Maximum cosine distance for `similarTo`. */
  maxDistance: number;
  /** Show a series as one stack (its cover). */
  stackSeries: boolean;
  /** Show all images of this series instead (in series order). */
  series: { id: number; name: string } | null;
  /** Show the images of this topic (cluster of alike content) instead. */
  cluster: { id: number; name: string } | null;
  /** Show the images of this variant group instead. */
  variantGroup: { id: number; size: number } | null;
  /** Show the images of this album (`specs/alben.md`); the other filters narrow it. */
  album: { id: number; name: string } | null;
}

export const DEFAULT_MAX_DISTANCE = 0.15;

export type PromptPresence = "any" | "yes" | "no";

/**
 * No rating filter. The catalog starts at "genau 0 Sterne" (unrated only); lists that
 * must show every image (a series, a prompt's images, similar images, the duplicate scan)
 * start from the defaults with this on top.
 */
export const ANY_RATING = { minRating: 0, ratingOp: "ge" } as const satisfies Partial<Filters>;

export const DEFAULT_FILTERS: Filters = {
  tags: [],
  match: "all",
  children: true,
  excludeTags: [],
  artists: [],
  works: [],
  untagged: false,
  minRating: 0,
  ratingOp: "eq",
  rejected: false,
  rejectedOnly: false,
  colors: [],
  colorMatch: "any",
  filename: "",
  content: "",
  contentLike: null,
  folder: null,
  order: "taken_desc",
  missing: "hide",
  damaged: false,
  variants: false,
  media: "all",
  extension: "",
  prompt: "",
  promptHash: null,
  promptLabel: null,
  hasPrompt: "any",
  hasSuggestion: "any",
  promptModel: null,
  promptSampler: null,
  stepsFrom: null,
  stepsTo: null,
  cfgFrom: null,
  cfgTo: null,
  paths: [],
  takenFrom: "",
  takenTo: "",
  camera: null,
  lens: null,
  focalFrom: null,
  focalTo: null,
  apertureFrom: null,
  apertureTo: null,
  isoFrom: null,
  isoTo: null,
  exposureFrom: null,
  exposureTo: null,
  sizeFrom: null,
  sizeTo: null,
  similarTo: null,
  maxDistance: DEFAULT_MAX_DISTANCE,
  stackSeries: true,
  series: null,
  cluster: null,
  variantGroup: null,
  album: null,
};
