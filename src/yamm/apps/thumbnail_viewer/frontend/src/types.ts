import type { FileInfo } from "@yamm/ui";

/** Descriptive fields (Darktable's metadata editor); `""` = cleared. */
export interface TextFields {
  title: string | null;
  description: string | null;
  creator: string | null;
  publisher: string | null;
  rights: string | null;
  notes: string | null;
}

export type TextField = keyof TextFields;

export const TEXT_FIELDS: { key: TextField; label: string; multiline?: boolean }[] = [
  { key: "title", label: "Titel" },
  { key: "description", label: "Beschreibung", multiline: true },
  { key: "creator", label: "Urheber" },
  { key: "publisher", label: "Herausgeber" },
  { key: "rights", label: "Rechte" },
  { key: "notes", label: "Notizen", multiline: true },
];

/** Camera and exposure (`exposure_time` in s, `focal_length` in mm). */
export interface CameraFields {
  camera_maker: string | null;
  camera_model: string | null;
  lens: string | null;
  exposure_time: number | null;
  aperture: number | null;
  iso: number | null;
  focal_length: number | null;
}

export interface CatalogImage extends TextFields, CameraFields {
  id: number;
  path: string;
  filename: string;
  folder: string;
  width: number | null;
  height: number | null;
  taken_at: string | null;
  /** Origin of `taken_at`: exif, darktable, prompt or file (modification time). */
  taken_source: string | null;
  /**
   * `video`: the thumbnail is a poster frame, `duration` is its length in seconds;
   * `pdf`: the thumbnail is the first page.
   */
  media_type: "image" | "video" | "pdf";
  duration: number | null;
  /**
   * What a browser needs to play a video, decided by the import: `native` plays as it is,
   * `remux`/`transcode` need a conversion first; `null`: no video or not checked yet.
   */
  video_playback?: "native" | "remux" | "transcode" | null;
  /** Size of the file in bytes (`null`: not found). */
  file_size: number | null;
  /** The file is a camera RAW file (by its suffix). */
  raw?: boolean;
  /** The JPEG the camera wrote with the RAW file (shown in its place). */
  companion?: { path: string; filename: string; size: number | null } | null;
  rating: number;
  rejected: boolean;
  color_labels: number[];
  tags: string[];
  /** Subset of `tags` assigned in YAMM (the others came from the Darktable import). */
  user_tags: string[];
  /** Upscaled versions (newest first) whose files still exist. */
  upscales: Upscale[];
  /** Set while the image shows its upscaled file (`path`) instead of the original. */
  original: UpscaledOriginal | null;
  /** The file was not found by the last check (moved/deleted). */
  missing: boolean;
  /** The file is damaged: truncated (thumbnail with a grey part) or unreadable (none). */
  file_damage: FileDamage | null;
  /** Pillow's message for `file_damage`. */
  file_error: string | null;
  /** Path as stored in Darktable. */
  source_path: string;
  /** Prompt the image was generated with (details via `promptApi.get`). */
  prompt_id: number | null;
  /** generators its prompt was converted for (proposals beside the image) */
  prompt_targets: PromptTarget[];
  /** Cosine distance to the source image (similarity results only). */
  distance?: number | null;
  /** The series (stack) the image belongs to. */
  series?: SeriesInfo | null;
  /** The same image in other formats of its export set (not in the catalog). */
  variants?: string[];
  /** The variant group the image belongs to: the duplicate scan does not pair its images. */
  variant_group?: VariantGroup | null;
}

/** A variant group (spec: varianten). */
export interface VariantGroup {
  id: number;
  /** images in the group, this one included */
  size: number;
}

export type SeriesKind = "camera" | "ai_batch" | "ai_variation" | "similar" | "manual" | "darktable";

/** A series of nearly equal images, shown as one stack with its cover. */
export interface SeriesInfo {
  id: number;
  name: string;
  kind: SeriesKind;
  size: number;
  cover_id: number | null;
  /** Place of the image in the series (0 = first). */
  position?: number | null;
}

/** A series of the overview with its time span. */
export interface SeriesSummary {
  id: number;
  name: string;
  kind: SeriesKind;
  size: number;
  cover_id: number | null;
  first_taken: string | null;
  last_taken: string | null;
  /** Number of different folders its images lie in. */
  folders: number;
  issues: SeriesIssue[];
}

/** Peculiarities of a series: only two images, several folders, no valid cover, gaps in the order. */
export type SeriesIssue = "pair" | "folders" | "cover" | "gaps";

export type SeriesIssueCounts = Record<SeriesIssue, number>;

export interface SeriesPage {
  total: number;
  items: SeriesSummary[];
}

export type SeriesSort = "name" | "size" | "date" | "created";

/** Search, sort and kind filter of the series overview. */
export interface SeriesQuery {
  q: string;
  kind: SeriesKind | "";
  /** only series with this peculiarity ("any": with at least one) */
  issue: SeriesIssue | "any" | "";
  sort: SeriesSort;
  descending: boolean;
}

export const DEFAULT_SERIES_QUERY: SeriesQuery = { q: "", kind: "", issue: "", sort: "date", descending: true };

/** A series proposed by the detection, images in series order. */
export interface SeriesProposal {
  kind: SeriesKind;
  name: string;
  image_ids: number[];
  cover_id: number;
}

export interface SeriesDetection {
  /** images looked at (those of the filter in no series) */
  images: number;
  /** all proposals found (`proposals` lists at most 2000) */
  total: number;
  proposals: SeriesProposal[];
}

/** Limits of the series detection. */
export interface SeriesDetectOptions {
  /** most seconds between two shots of a burst */
  cameraGap: number;
  /** most seconds between two generated images */
  aiGap: number;
  /** limit AI series by `aiGap` (off: any time apart) */
  checkAiGap: boolean;
  /** split where the picture changes (stored analyses) */
  checkLook: boolean;
  /** most cosine distance between neighbours */
  maxDistance: number;
  /** fewest images of a proposed series (at least 2) */
  minImages: number;
}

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

/** Whether and how the server writes titles and descriptions (captioner). */
export interface CaptionStatus {
  /** the model can run (the server has the clip extra) */
  available: boolean;
  /** the model's Hugging Face id */
  model: string;
  language: "de" | "en";
}

/** Generators a prompt can be converted for. */
export type PromptTarget = "sdxl" | "midjourney" | "flux";

/** A prompt converted for another generator, saved beside the image. */
export interface PromptSuggestion {
  id: number;
  image_id: number;
  target: PromptTarget;
  text: string;
  negative: string | null;
  /** what the target cannot express and was dropped */
  notes: string | null;
  model: string | null;
  created_at: string;
}

/** State of a prompt conversion job. */
export interface ConversionJob {
  id: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  error: string | null;
  phase: "queued" | "loading" | "converting" | "done";
  saved: PromptTarget[];
  targets: PromptTarget[];
}

export type CaptionField = "title" | "description";

export interface CaptionOptions {
  fields: CaptionField[];
  /** replace texts the images have already */
  overwrite: boolean;
  /** hand the linked prompt to the model as a hint */
  use_prompt: boolean;
}

export interface CaptionJob {
  id: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  params: { images?: number; fields?: CaptionField[]; overwrite?: boolean; use_prompt?: boolean };
  progress: {
    /** queued, loading (model), describing, done */
    phase: string;
    total: number;
    processed: number;
    written: number;
    skipped: number;
    failed: number;
    eta_seconds: number | null;
    last_image_id: number | null;
    last_title: string | null;
  } | null;
  result: { images: number; written: number; skipped: number; failed: number } | null;
  cancellable: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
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
  phase: "queued" | "loading" | "checking" | "encoding" | "comparing" | "done";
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

export interface Upscale {
  id: number;
  name: string;
  model: string;
  scale: number;
  /** Serves the upscaled file. */
  url: string;
}

export interface ImagePage {
  /** Null when not counted (the next pages). */
  total: number | null;
  offset: number;
  images: CatalogImage[];
}

export interface Tag {
  id: number;
  path: string;
  name: string;
  depth: number;
  parent_id: number | null;
  direct: number;
  total: number;
  user_created: boolean;
  /** other words for the same thing (typing one gives this tag) */
  synonyms: string[];
}

export interface TaggingResult {
  images: Record<string, { tags: string[]; user_tags: string[] }>;
  tags: Tag[];
}

export interface CatalogFolder {
  folder: string;
  images: number;
}

/** Damage of a catalog image's file (see `CatalogImage.file_damage`). */
export type FileDamage = "truncated" | "unreadable";

export interface CatalogStats {
  images: number;
  tags: number;
  last_synced: string | null;
  darktable_library: string;
  missing: number;
  /** present images whose file is truncated or unreadable */
  damaged: number;
  /** folders that cannot be reached at all (drive not connected, not mounted) */
  unreachable: { path: string; images: number }[];
  /** the server runs in a container: unreachable folders must be mounted there */
  in_container: boolean;
  /** the search by content can encode texts (the server has the clip extra) */
  semantic_search: boolean;
  /** videos can be imported (the server has the video extra) */
  video: boolean;
  /** camera RAW files can be read (the server has the raw extra) */
  raw: boolean;
}

export interface MaintenanceJob {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  thumbnails: boolean;
  total: number;
  checked: number;
  missing: number;
  newly_missing: number;
  found_again: number;
  thumbnails_created: number;
  /** Files that cannot be read at all. */
  thumbnail_errors: number;
  /** Files that end too early (thumbnail with a grey part). */
  truncated: number;
  /** Catalog images whose damage mark was set, changed or removed. */
  damage_changed: number;
  /** Thumbnails deleted afterwards (images that left the catalog, vanished files). */
  thumbnails_removed: number;
  /** Images without a date that got the file's modification time. */
  dated: number;
  /** PNG/WebP variants of export sets removed from the catalog. */
  variants_removed?: number;
  /** Prompts whose sidecar was deleted on disk, removed from the database. */
  prompts_forgotten?: number;
  /** RAW+JPEG pairs whose JPEG vanished (the RAW file stands alone now). */
  companions_dropped?: number;
  /** Images without a lens that got one from their file's EXIF (once per catalog). */
  lenses_named?: number;
  /** Videos imported earlier that learnt whether a browser plays them. */
  videos_checked?: number;
  seconds: number;
}

export type MissingMode = "hide" | "show" | "only";

/** A catalog job: Darktable/folder import or XMP export. */
export interface CatalogJob {
  id: string;
  kind: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  params: Record<string, unknown>;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  progress: Record<string, number | string | null | string[]> | null;
  result: Record<string, number | string | null | string[]> | null;
}

/** Into the folder `target`, or rename a single folder to `name`. */
export type MoveTarget = { target: string } | { name: string };

/** What deleting a folder would move into the trash (`/api/files/delete-folder/preview`). */
export interface FolderDeletePreview {
  folder: string;
  /** catalog images below the folder (sub-folders included) */
  images: number;
  /** files on disk below it (any kind) and their bytes */
  files: number;
  size: number;
  /** sub-folders at any depth */
  folders: number;
  trash_dir: string;
}

/** Catalog images below a folder and its watched folders (`/api/catalog/folder/remove`). */
export interface FolderRemoval {
  folder: string;
  /** catalog images below the folder (sub-folders included) */
  images: number;
  /** watched folders at or below it */
  watches: number;
}

export interface MovePreview {
  moves: {
    source: string;
    target: string;
    /** an image file (moves with its sidecars) rather than a folder */
    file: boolean;
    sidecars: string[];
    /** catalog images and prompts whose paths move */
    images: number;
    prompts: number;
  }[];
}

/** Split the numbered folders (`NN_name`) of `parent` at `limit` images each. */
export interface SplitRequest {
  parent: string;
  limit: number;
  /** name part of new folders (`null`: the most common one) */
  name: string | null;
  /** numbered folder left out (new images arrive there) */
  hotfolder: string | null;
  delete_empty: boolean;
}

export interface SplitPreview {
  name: string;
  limit: number;
  /** every numbered folder (choices for the hotfolder) */
  numbered: string[];
  folders: { path: string; before: number; after: number; new: boolean; others: number }[];
  images: number;
  groups: number;
}

export interface ImageMeta extends TextFields {
  rating: number;
  rejected: boolean;
  color_labels: number[];
}

export interface ImageEdit extends Partial<Record<TextField, string>> {
  rating?: number;
  rejected?: boolean;
  add_labels?: number[];
  remove_labels?: number[];
}

/** Images to export: the selection (ids) or everything matching the filter. */
export type ExportTarget = { image_ids: number[] } | { filter: Filters };

export interface UpscaleOptions {
  available: boolean;
  reason: string | null;
  models: string[];
  model: string;
  scale: number;
  scales: number[];
  output_dir: string;
  /** catalog images are written next to their original and then show the result */
  beside_source: boolean;
}

/** The original of an image that shows its upscaled file. */
export interface UpscaledOriginal {
  path: string;
  filename: string;
  width: number | null;
  height: number | null;
  model: string | null;
  scale: number | null;
}

/** Pairs split up by "Begleitbild lösen": the RAW entries and the JPEGs' new entries. */
export interface DetachResult {
  detached: { raw_id: number; jpeg_id: number }[];
}

/** A joined pair: the RAW entry stays, the JPEG's entry is gone. */
export interface PairJoinResult {
  image_id: number;
  dropped_id: number;
}

export interface RestoreResult {
  restored: number;
  moved: Record<string, string>;
  /** upscaled path → reason; these images keep their upscaled file */
  failed: Record<string, string>;
}

export interface UpscaleItem {
  input: string;
  output: string;
  status: "pending" | "running" | "done" | "skipped" | "failed";
  error: string | null;
  seconds: number | null;
}

export interface UpscaleJob {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  model: string;
  scale: number;
  output_dir: string;
  total: number;
  finished: number;
  done: number;
  skipped: number;
  failed: number;
  current: string | null;
  items: UpscaleItem[];
}

/** Which files the catalog shows: all, only images, only videos or only PDFs. */
/** `convert`: videos a browser cannot play as they are (to be repacked or encoded). */
export type MediaFilter = "all" | "image" | "video" | "pdf" | "raw" | "convert";

export type SortOrder = "taken_desc" | "taken" | "rating" | "name";

export type RatingOp = "ge" | "eq" | "le";

export interface Filters {
  tags: string[];
  match: "all" | "any";
  children: boolean;
  /** Leave out images carrying any of these tags (with sub-tags if `children`). */
  excludeTags: string[];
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
}

export const DEFAULT_MAX_DISTANCE = 0.15;

export type PromptPresence = "any" | "yes" | "no";

export interface PromptParams {
  model: string | null;
  sampler: string | null;
  seed: number | null;
  steps: number | null;
  cfg_scale: number | null;
  width: number | null;
  height: number | null;
  generated_at: string | null;
}

/** A prompt text with the numbers of its sidecars and images. */
export interface PromptGroup extends PromptParams {
  id: number;
  effective_hash: string;
  effective: string;
  negative: string | null;
  files: number;
  images: number;
  favorite: boolean;
  sample_image_ids: number[];
}

export interface PromptPage {
  total: number;
  offset: number;
  items: PromptGroup[];
}

export interface PromptDetail extends PromptParams {
  id: number;
  effective_hash: string;
  effective: string;
  core: string;
  starter: string | null;
  ending: string | null;
  negative: string | null;
  source_path: string;
  format: string;
  favorite: boolean;
  files: number;
  images: number;
}

export interface PromptStats {
  files: number;
  texts: number;
  images: number;
  /** sidecars no catalog image is linked to */
  unlinked: number;
}

/** A sidecar without catalog image and why. */
export interface UnlinkedPrompt {
  id: number;
  source_path: string;
  key: string;
  reason: "not_in_catalog" | "no_image" | "folder_missing";
  /** the image file found next to it (`not_in_catalog`) */
  image: string | null;
}

export interface UnlinkedPage {
  total: number;
  offset: number;
  items: UnlinkedPrompt[];
}

/** Sidecars without image found (dry run) or moved into the trash. */
export interface OrphanTrashResult {
  orphans: number;
  moved: number;
  /** already gone from disk (their prompts were dropped) */
  vanished: number;
  failed: Record<string, string>;
  /** unlinked prompts kept: image not in the catalog or folder not readable */
  kept: number;
  trash_dir: string;
}

export type PromptOrder = "newest" | "images";

export interface PromptQuery {
  q: string;
  favorites: boolean;
  linkedOnly: boolean;
  order: PromptOrder;
}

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
  media: "all",
  extension: "",
  prompt: "",
  promptHash: null,
  promptLabel: null,
  hasPrompt: "any",
  hasSuggestion: "any",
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
  similarTo: null,
  maxDistance: DEFAULT_MAX_DISTANCE,
  stackSeries: true,
  series: null,
  cluster: null,
};

/** Images deleted: files moved into `trash_dir` with their XMP and prompt JSON files. */
/** Files deleting some images would move into the trash folder. */
export interface DeletePreview {
  images: number;
  files: string[];
  /** image paths whose file is already gone (only their sidecars move) */
  missing: string[];
  /** upscaled images whose original exists (moved only with `withOriginals`) */
  originals: number;
}

export interface DeleteResult {
  images: number;
  moved: Record<string, string>;
  /** image path → error; these images stay in the catalog */
  failed: Record<string, string>;
  prompts: number;
  trash_dir: string;
}

/** A saved filter ("collection"). */
export interface Collection {
  id: number;
  name: string;
  filter: Partial<Filters>;
  updated_at: string;
}

/** Metadata copied from one image (a snapshot, like Darktable's copy). */
export interface MetadataClipboard {
  sourceId: number;
  filename: string;
  rating: number;
  rejected: boolean;
  color_labels: number[];
  tags: string[];
  texts?: Partial<TextFields>;
}

/** Which parts to paste and how (labels/tags added, or replaced). */
export interface PasteOptions {
  rating: boolean;
  rejected: boolean;
  labels: boolean;
  tags: boolean;
  /** Descriptive fields (title, description, …), set exactly. */
  texts: boolean;
  replace: boolean;
}

export const DEFAULT_PASTE: PasteOptions = {
  rating: true,
  rejected: false,
  labels: true,
  tags: true,
  texts: false,
  replace: false,
};

export interface PasteResult {
  images: Record<
    string,
    TextFields & { rating: number; rejected: boolean; color_labels: number[]; tags: string[]; user_tags: string[] }
  >;
  tags: Tag[];
}

export interface CameraCount {
  name: string;
  maker: string | null;
  images: number;
}

/** Smallest and largest value of a shot setting in the catalog. */
export interface ShotRange {
  min: number;
  max: number;
}

export interface Cameras {
  cameras: CameraCount[];
  lenses: CameraCount[];
  /** Ranges of the shot settings (null: no image has a value). */
  ranges: Record<"focal" | "aperture" | "iso" | "exposure", ShotRange | null>;
}

export interface BackupOptions {
  directory: string;
  keep: number;
  /** Hours between scheduled backups; 0: no schedule. */
  interval_hours: number;
  embeddings: boolean;
}

export interface BackupFile {
  name: string;
  size: number;
  created: string;
  /** YAMM version that wrote it; null for backups made before versions were stored. */
  yamm_version: string | null;
  /** This YAMM can restore it (false: written by a newer YAMM). */
  restorable: boolean;
  restore_note: string;
  /** "list": readable when written; "restore": restored for a test; null: unknown. */
  verified: "list" | "restore" | null;
  verified_at: string | null;
}

export interface BackupState {
  options: BackupOptions;
  /** Newest first. */
  backups: BackupFile[];
  job: CatalogJob | null;
  /** False: options cannot be saved (no state file configured). */
  persisted: boolean;
  /** Newest test restore. */
  verify_job: CatalogJob | null;
}

/** One check of the status page (`/api/status`). */
export interface StatusCheck {
  key: string;
  label: string;
  /** "off": not configured. */
  level: "ok" | "warn" | "error" | "off";
  detail: string;
}

/** A job of any queue with a summary of its progress (`/api/jobs`); unknown values are null. */
export interface JobDetail {
  id: string;
  kind: string;
  /** the queue it runs in: Katalog, Hochskalieren, Videos, GIFs, Analyse, Bildmodell */
  queue: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  params: Record<string, unknown>;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  /** seconds since it started (until it finished) */
  seconds: number | null;
  /** queued: how many jobs of its queue come first */
  position: number | null;
  cancellable: boolean;
  done: number | null;
  total: number | null;
  fraction: number | null;
  current: string | null;
  phase: string | null;
  eta_seconds: number | null;
  progress: unknown;
  result: unknown;
}

export interface JobsOverview {
  /** queued and running jobs, oldest first */
  active: JobDetail[];
  /** the newest finished jobs */
  finished: JobDetail[];
}

/** Size of a catalog's database and of the active catalog's tables (status page). */
export interface Storage {
  catalogs: { database: string; name: string; bytes: number; active: boolean }[];
  /** Largest first; `rows` is the planner's estimate (0: never analysed). */
  tables: { name: string; total_bytes: number; index_bytes: number; rows: number }[];
}

/** One AI model of the installation (`/api/about`). */
export interface AboutModel {
  key: string;
  /** what YAMM uses it for */
  purpose: string;
  model: string;
  /** the version downloaded (Hugging Face commit, weights file); null: not yet */
  revision: string | null;
  details: string;
  /** whether the optional extra it needs is installed */
  installed: boolean;
  extra: string | null;
}

/** What the installation consists of (`/api/about`, "Über YAMM"). */
export interface About {
  version: string;
  python: string;
  platform: string;
  executable: string;
  database: {
    server: string | null;
    pgvector: string | null;
    catalog: string;
    database: string;
    schema_revision: string | null;
  };
  models: AboutModel[];
  libraries: { name: string; version: string | null }[];
}

export interface Status {
  version: string;
  catalog: string;
  /** The worst level among the checks. */
  level: "ok" | "warn" | "error";
  checked_at: string;
  checks: StatusCheck[];
  /** null: the sizes could not be read. */
  storage: Storage | null;
}

/** A folder checked regularly for new images (`/api/catalog/watch`). */
export interface WatchFolder {
  id: number;
  path: string;
  recursive: boolean;
  checked_at: string | null;
  /** New images the last check found (imported right after it). */
  found: number;
  /** Why the last check failed (e.g. folder not reachable). */
  error: string | null;
}

export interface WatchState {
  /** Minutes between two checks; 0: only on demand. */
  interval_minutes: number;
  folders: WatchFolder[];
  /** Newest folder import started by the watch. */
  job: CatalogJob | null;
  /** newest hotfolder run (archives unpacked, images sorted, problems) */
  hotfolder_job: CatalogJob | null;
}

/** Sub-folders of `path` (folder chooser). */
export interface BackupDirs {
  path: string;
  parent: string | null;
  dirs: string[];
}

/** A catalog: one database of its own (`/api/catalogs`). */
export interface CatalogInfo {
  database: string;
  name: string;
  color: string | null;
  /** No XMP export and no deleting into the trash (the files belong to other catalogs too). */
  protect_files: boolean;
  /** The folder view may split numbered folders (`NN_name`). */
  folder_split: boolean;
  /** A watched folder named `hotfolder` unpacks archives into its numbered siblings. */
  hotfolder: boolean;
  /** Images per numbered folder (hotfolder, default of "Ordner aufteilen"). */
  folder_limit: number;
  /** Days between two scheduled database maintenance runs (0: only on demand). */
  maintenance_days: number;
  /** Hour of the day (server time) from which a due run may start. */
  maintenance_hour: number;
  /** End of the last maintenance run and what it did. */
  maintenance_at: string | null;
  maintenance_result: MaintenanceResult | null;
  /** When the next scheduled run is due (null: none). */
  maintenance_next: string | null;
  /** Folders (and everything below) the folder view hides in this catalog (absolute paths). */
  hidden_dirs: string[];
  /** Folders whose images the duplicate scan does not compare with each other (spec: varianten). */
  variant_dirs: string[];
  /** The catalog type: which features the catalog offers. */
  kind: CatalogKind;
  /** The features of `kind` (computed by the server). */
  features: Feature[];
  /** The database of `<Database> Url`: cannot be deleted. */
  default: boolean;
  active: boolean;
  created_at: string | null;
}

/** What a database maintenance run did. */
export interface MaintenanceResult {
  pruned_embeddings: number;
  tables: number;
  size_before: number;
  size_after: number;
  seconds: number;
  /** Embeddings of removed images still within the grace period. */
  waiting_embeddings?: number;
  /** Vector tables whose HNSW index was rebuilt. */
  reindexed?: string[];
  /** Entries of removed files that are gone for good, forgotten. */
  pruned_removed_files?: number;
  /** Entries of the undo history past their 30 days, dropped. */
  pruned_undo?: number;
}

export interface CatalogsState {
  active: CatalogInfo;
  catalogs: CatalogInfo[];
  /** False: the server cannot list, create or switch catalogs. */
  manageable: boolean;
}

/** The type of a catalog (`specs/katalogtyp.md`). */
export type CatalogKind = "generative" | "photo" | "mixed";

/** A feature a catalog type offers or not. */
export type Feature = "prompts" | "folder_split" | "gifjoin" | "exif_filters" | "raw";

export interface CatalogCreate {
  name: string;
  color?: string | null;
  /** Required in the UI (preset "Gemischt"). */
  kind: CatalogKind;
  protect_files: boolean;
  embeddings_from?: string | null;
  tags_from?: string | null;
  tags_exclude?: string[];
  switch: boolean;
}

export interface CatalogUpdate {
  name?: string;
  color?: string;
  kind?: CatalogKind;
  protect_files?: boolean;
  folder_split?: boolean;
  hotfolder?: boolean;
  folder_limit?: number;
  maintenance_days?: number;
  maintenance_hour?: number;
  /** Replaces the list of hidden folders. */
  hidden_dirs?: string[];
  /** Replaces the list of variant folders. */
  variant_dirs?: string[];
}

/** A tag of the source catalog; `exists`: the target has it already. */
export interface TagPreview {
  path: string;
  name: string;
  depth: number;
  images: number;
  exists: boolean;
}

export interface TagTransferResult {
  created: string[];
  existing: number;
  excluded: number;
}

/** Replacing a video by a browser-playable MP4 (`state` ready: `url` plays the new file). */
export interface Playback {
  state: "none" | "queued" | "running" | "ready" | "failed";
  /** `native`: the file itself suits browsers, so the browser lacks the codec */
  plan: "native" | "remux" | "transcode" | null;
  /** 0..1 while running */
  progress: number;
  error: string | null;
  job_id: string | null;
  url: string | null;
}

/** One GIF of a join proposal. */
export interface GifPiece {
  id: number;
  filename: string;
  frames: number;
  /** running time in milliseconds */
  duration: number;
  width: number;
  height: number;
}

/** How well the second GIF continues the first (`sure`: a clear match). */
export interface GifSeam {
  first_id: number;
  second_id: number;
  cost: number;
  sure: boolean;
}

export interface GifProposal {
  pieces: GifPiece[];
  seams: GifSeam[];
}

export interface GifMergeJob {
  id: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  progress: number;
  error: string | null;
  /** The new catalog image once the job is done. */
  image_id: number | null;
  filename: string | null;
}

/** Chosen images a video leaves out (`/api/image-video/preview`). */
export interface ImageVideoSkipped {
  rejected: number;
  videos: number;
  pdfs: number;
  missing: number;
  /** removed from the catalog in the meantime */
  unknown: number;
}

/** What a video of the chosen images would be. */
export interface ImageVideoPreview {
  images: number;
  frames: number;
  seconds: number;
  skipped: ImageVideoSkipped;
  first: { id: number; filename: string } | null;
  /** the usable images in the video's order, only for few enough to sort by hand */
  ids: number[];
  /** ordered by similarity: images not analysed yet (no vectors), placed at the end */
  unordered: number;
}

/** State of a video made from images (same shape as a GIF join). */
export type ImageVideoJob = GifMergeJob;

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
}

export interface Topics {
  clusters: Topic[];
  /** analysed images with a present file (what a rebuild clusters) */
  analysed: number;
}

/** A change to catalog images that can be (or was) taken back (`/api/catalog/undo`). */
export interface UndoEntry {
  id: number;
  created_at: string;
  /** `edit`, `tagging`, `paste` or `remove` */
  action: string;
  label: string;
  images: number;
  undone_at: string | null;
  restored: number | null;
  skipped: number | null;
}

/** What taking a change back did. */
export interface UndoResult {
  id: number;
  action: string;
  restored: number;
  /** images left alone: changed again since (or their path is in the catalog again) */
  skipped: number;
  image_ids: number[];
}
