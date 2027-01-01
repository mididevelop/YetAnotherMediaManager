/** Catalogs, backups and the server's status. */

import type { CatalogJob } from "./jobs.ts";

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

export interface TrashOptions {
  /** Delete old day folders without asking (off by default). */
  auto: boolean;
  keep_days: number;
}

/** What was deleted on one day; `age` in days. */
export interface TrashDay {
  name: string;
  age: number;
  files: number;
  size: number;
}

export interface TrashState {
  directory: string;
  options: TrashOptions;
  /** Oldest first. */
  days: TrashDay[];
  job: CatalogJob | null;
  /** False: options cannot be saved (no state file configured). */
  persisted: boolean;
  /** Why nothing may be deleted here. */
  blocked: string | null;
}

/** One check of the status page (`/api/status`). */
export interface StatusCheck {
  key: string;
  label: string;
  /** "off": not configured. */
  level: "ok" | "warn" | "error" | "off";
  detail: string;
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
export type CatalogKind = "generative" | "digital_art" | "photo" | "mixed";

/** A feature a catalog type offers or not. */
export type Feature = "prompts" | "folder_split" | "gifjoin" | "exif_filters" | "raw" | "name_tags" | "video_upscale" | "captioner" | "gps" | "orientation";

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
