/** Background jobs: upscaling, GIF joins, image videos, maintenance and the job overview. */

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
  /** Images whose position was read from their file (once per catalog). */
  located?: number;
  /** Videos imported earlier that learnt whether a browser plays them. */
  videos_checked?: number;
  /** Videos whose dim poster frame was looked for again (once per catalog). */
  posters_renewed?: number;
  seconds: number;
}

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

/** Whether this catalog upscales videos (types "KI-Bilder" and "Digital Art") and whether Video2X runs. */
export interface VideoUpscaleOptions {
  offered: boolean;
  available: boolean;
  reason: string | null;
  model: string | null;
  /** long side of an upscaled video */
  max_side: number;
  /** the long sides offered, largest (the default) first */
  sides?: number[];
  beside_source: boolean;
}

export interface VideoUpscaleItem {
  image_id: number;
  source: string;
  output: string;
  width: number;
  height: number;
  factor: number;
  target_width: number;
  target_height: number;
  /** an animated GIF (becomes an animated WebP) */
  animated: boolean;
  status: "pending" | "running" | "done" | "skipped" | "failed";
  error: string | null;
}

export interface VideoUpscaleJob {
  id: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  error: string | null;
  total: number;
  done: number;
  fraction: number;
  current: string | null;
  /** `video2x` (AI) or `encode` (the final MP4) */
  phase: string | null;
  videos: VideoUpscaleItem[];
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
