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
