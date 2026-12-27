/** Catalog images, their tags and metadata, and what editing them returns. */

import type { Filters } from "./filters.ts";
import type { PromptTarget } from "./prompts.ts";
import type { SeriesInfo } from "./series.ts";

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

/** Where an image was taken: degrees (WGS84), metres, and where the position came from. */
export interface ImageLocation {
  latitude: number;
  longitude: number;
  altitude: number | null;
  /** `exif`, `darktable`, `exchange` or `user` (set by hand) */
  source: string | null;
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
  /** Second of a video's poster frame chosen by hand (`null`: chosen by YAMM). */
  poster_time?: number | null;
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
  /** those of them only a name in the path gave */
  name_tags: string[];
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
  /** the file name before YAMM first renamed the file (spec: umbenennen) */
  old_name?: string | null;
  /** Where it was taken (`null`: unknown or removed by hand; spec: gps). */
  location?: ImageLocation | null;
}

/** A variant group (spec: varianten). */
export interface VariantGroup {
  id: number;
  /** images in the group, this one included */
  size: number;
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
  /** Bytes of all matching files, and how many of them were not measured yet. */
  total_size: number | null;
  unsized: number | null;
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
  images: Record<string, { tags: string[]; user_tags: string[]; name_tags: string[] }>;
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
/** How the order of a whole album can be written anew. */
export type AlbumSort = "name" | "taken" | "reverse";

export interface Collection {
  id: number;
  name: string;
  /** a saved filter, or an album: a list of images in an order of its own */
  kind: "filter" | "album";
  /** number of images of an album (`null` for a filter) */
  images: number | null;
  /** the saved filter (an album does not use it) */
  filter: Partial<Filters>;
  /** slideshow settings of its own (`SlideshowSettings` as stored); `null`: the browser's */
  slideshow: Record<string, unknown> | null;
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
    TextFields & { rating: number; rejected: boolean; color_labels: number[]; tags: string[]; user_tags: string[]; name_tags: string[] }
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
