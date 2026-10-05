export interface CatalogImage {
  id: number;
  path: string;
  filename: string;
  folder: string;
  width: number | null;
  height: number | null;
  taken_at: string | null;
  rating: number;
  rejected: boolean;
  color_labels: number[];
  tags: string[];
  /** Subset of `tags` assigned in YAMM (the others came from the Darktable import). */
  user_tags: string[];
  /** Upscaled versions (newest first) whose files still exist. */
  upscales: Upscale[];
  /** The file was not found by the last check (moved/deleted). */
  missing: boolean;
  /** Path as stored in Darktable. */
  source_path: string;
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
  total: number;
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
}

export interface TaggingResult {
  images: Record<string, { tags: string[]; user_tags: string[] }>;
  tags: Tag[];
}

export interface CatalogFolder {
  folder: string;
  images: number;
}

export interface CatalogStats {
  images: number;
  tags: number;
  last_synced: string | null;
  darktable_library: string;
  missing: number;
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
  thumbnail_errors: number;
  seconds: number;
}

export type MissingMode = "hide" | "show" | "only";

/** A catalog job: Darktable/folder import or XMP export. */
export interface CatalogJob {
  id: string;
  kind: string;
  status: "queued" | "running" | "done" | "failed";
  params: Record<string, unknown>;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  progress: Record<string, number | string | null | string[]> | null;
  result: Record<string, number | string | null | string[]> | null;
}

export interface ImageMeta {
  rating: number;
  rejected: boolean;
  color_labels: number[];
}

export interface ImageEdit {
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

export type SortOrder = "taken_desc" | "taken" | "rating" | "name";

export interface Filters {
  tags: string[];
  match: "all" | "any";
  children: boolean;
  minRating: number;
  rejected: boolean;
  colors: number[];
  folder: string | null;
  order: SortOrder;
  missing: MissingMode;
}

export const DEFAULT_FILTERS: Filters = {
  tags: [],
  match: "all",
  children: true,
  minRating: 0,
  rejected: false,
  colors: [],
  folder: null,
  order: "taken_desc",
  missing: "hide",
};
