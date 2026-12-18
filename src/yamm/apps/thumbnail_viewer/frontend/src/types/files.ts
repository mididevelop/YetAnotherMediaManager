/** Folders and files: moving, splitting, deleting and watching them. */

import type { CatalogJob } from "./jobs.ts";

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

/** What to rename to one scheme of names (`specs/umbenennen.md`): a folder or catalog images. */
export interface RenameRequest {
  dir?: string | null;
  recursive?: boolean;
  image_ids?: number[];
  drop_post_ids: boolean;
  drop_hashes: boolean;
  /** image id → stem given by hand */
  overrides: Record<number, string>;
  /** images left as they are */
  exclude: number[];
}

/** Which rows of the preview to show. */
export type RenameOnly = "all" | "changes" | "numbered" | "tags" | "problems";

/** Why a name changed (`form`, `hash`, `post_id`, `artist`, `filler`, `copy`, `cut`, `tags`, `folder`, `number`, `manual`). */
export type RenameReason = string;

export interface RenameRow {
  image_id: number;
  folder: string;
  old: string;
  new: string;
  reasons: RenameReason[];
  /** `missing`, `taken`, `invalid` or `same_suffix`: the file keeps its name */
  problem: string | null;
  excluded: boolean;
}

export interface RenamePreview {
  label: string;
  counts: {
    images: number;
    changes: number;
    unchanged: number;
    numbered: number;
    tags: number;
    problems: number;
    excluded: number;
    files: number;
    folders: number;
  };
  /** rows matching `only` */
  total: number;
  rows: RenameRow[];
}

/** A run of renaming; kept for good, can be taken back once. */
export interface RenameRun {
  id: number;
  created_at: string;
  label: string;
  images: number;
  files: number;
  reverted_at: string | null;
  result: { restored?: number; skipped?: string[] } | null;
}

/** An uploaded exchange archive (`POST /api/exchange/uploads`) and what it holds. */
export interface ExchangeUpload {
  upload: string;
  name: string;
  images: number;
  bytes: number;
  /** the catalog it was exported from */
  catalog: string | null;
  exported_at: string | null;
  yamm_version: string | null;
}
