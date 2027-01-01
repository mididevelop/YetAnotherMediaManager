/** Version, catalogs, files and folders, watched folders, backups, jobs and status. */

import { request } from "@yamm/ui";
import type {
  About,
  BackupDirs,
  BackupOptions,
  BackupState,
  CatalogCreate,
  CatalogJob,
  CatalogsState,
  CatalogUpdate,
  FolderDeletePreview,
  JobDetail,
  JobsOverview,
  MovePreview,
  MoveTarget,
  RenameOnly,
  RenamePreview,
  RenameRequest,
  RenameRun,
  SplitPreview,
  SplitRequest,
  Status,
  TagPreview,
  TagTransferResult,
  TrashOptions,
  TrashState,
  WatchState,
} from "../types";

/** The installed YAMM version (from the git tag, e.g. `0.2.0` or `0.2.1.dev3+g1a2b3c4`). */
export const versionApi = {
  get: () => request<{ version: string }>("/api/version"),
  /** Versions of YAMM, Python, the database, the AI models and libraries ("Über YAMM"). */
  about: () => request<About>("/api/about"),
};

export const watchApi = {
  state: () => request<WatchState>("/api/catalog/watch"),
  /** Watch `folder` and check it right away (imports it if it is not in the catalog). */
  add: (folder: string, recursive: boolean) =>
    request<WatchState>("/api/catalog/watch", { method: "POST", body: JSON.stringify({ folder, recursive }) }),
  remove: (id: number) => request<WatchState>(`/api/catalog/watch/${id}`, { method: "DELETE" }),
  check: () => request<WatchState>("/api/catalog/watch/check", { method: "POST" }),
};

/** The trash folder: what lies in it and deleting it for good (spec: papierkorb). */
export const trashApi = {
  state: () => request<TrashState>("/api/trash"),
  saveOptions: (options: TrashOptions) =>
    request<TrashState>("/api/trash/options", { method: "PUT", body: JSON.stringify(options) }),
  /** Delete these day folders for good: a job of kind `trash_empty`. */
  empty: (folders: string[]) =>
    request<CatalogJob>("/api/trash/empty", { method: "POST", body: JSON.stringify({ folders }) }),
};

/** File manager of the folder view: the catalog paths follow every change. */
export const filesApi = {
  createFolder: (parent: string, name: string) =>
    request<{ path: string }>("/api/files/folder", { method: "POST", body: JSON.stringify({ parent, name }) }),
  /** Where each source would go and what the catalog takes along (nothing changes). */
  movePreview: (sources: string[], to: MoveTarget) =>
    request<MovePreview>("/api/files/move/preview", { method: "POST", body: JSON.stringify({ sources, ...to }) }),
  /** Move (or rename) in the background: a catalog job of kind `file-move`. */
  move: (sources: string[], to: MoveTarget) =>
    request<CatalogJob>("/api/files/move", { method: "POST", body: JSON.stringify({ sources, ...to }) }),
  /** How splitting the numbered folders of `parent` would leave them (nothing changes). */
  splitPreview: (body: SplitRequest) =>
    request<SplitPreview>("/api/files/split/preview", { method: "POST", body: JSON.stringify(body) }),
  /** Split in the background: a catalog job of kind `folder-split`. */
  split: (body: SplitRequest) =>
    request<CatalogJob>("/api/files/split", { method: "POST", body: JSON.stringify(body) }),
  /** What deleting `folder` with everything in it would move into the trash (nothing changes). */
  deleteFolderPreview: (folder: string) =>
    request<FolderDeletePreview>("/api/files/delete-folder/preview", {
      method: "POST",
      body: JSON.stringify({ folder }),
    }),
  /** Delete `folder` with everything in it in the background: a catalog job of kind `folder-delete`. */
  deleteFolder: (folder: string) =>
    request<CatalogJob>("/api/files/delete-folder", { method: "POST", body: JSON.stringify({ folder }) }),
  /** Convert the PSD files of these images into JPEG files: a catalog job of kind `psd-convert`. */
  convert: (imageIds: number[], trash: boolean) =>
    request<CatalogJob>("/api/files/convert", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, trash }),
    }),
  /** Repair the truncated files of these images in place: a catalog job of kind `file-repair`. */
  repair: (imageIds: number[], mode: RepairMode) =>
    request<CatalogJob>("/api/files/repair", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, mode }),
    }),
};

/** How a truncated file is repaired: cut away the missing part or keep it (grey). */
export type RepairMode = "crop" | "rewrite";

/** Renaming catalog files to one scheme of names (`/api/rename`, spec: umbenennen). */
export const renameApi = {
  /** A page of the new names (nothing changes). */
  preview: (body: RenameRequest, only: RenameOnly, offset = 0, limit = 500) =>
    request<RenamePreview>("/api/rename/preview", {
      method: "POST",
      body: JSON.stringify({ ...body, only, offset, limit }),
    }),
  /** Rename in the background: a catalog job of kind `file-rename`. */
  start: (body: RenameRequest) => request<CatalogJob>("/api/rename", { method: "POST", body: JSON.stringify(body) }),
  runs: () => request<RenameRun[]>("/api/rename/runs"),
  /** Rename the files of a run back: a catalog job of kind `rename-revert`. */
  revert: (id: number) => request<CatalogJob>(`/api/rename/runs/${id}/revert`, { method: "POST" }),
};

export const statusApi = {
  get: () => request<Status>("/api/status"),
};

/** All background jobs of the catalog in one list (`/api/jobs`). */
export const jobsApi = {
  list: (finished = 20) => request<JobsOverview>(`/api/jobs?finished=${finished}`),
  cancel: (id: string) => request<JobDetail>(`/api/jobs/${id}/cancel`, { method: "POST" }),
  /** Takes a job out of the list and the database; an active one is stopped too. */
  remove: (id: string) => request<void>(`/api/jobs/${id}`, { method: "DELETE" }),
  /** Deletes all finished jobs. */
  clear: () => request<{ removed: number }>("/api/jobs", { method: "DELETE" }),
};

export const backupApi = {
  state: () => request<BackupState>("/api/backup"),
  start: () => request<CatalogJob>("/api/backup", { method: "POST" }),
  verify: (name: string) =>
    request<CatalogJob>(`/api/backup/verify?name=${encodeURIComponent(name)}`, { method: "POST" }),
  saveOptions: (options: BackupOptions) =>
    request<BackupState>("/api/backup/options", { method: "PUT", body: JSON.stringify(options) }),
  dirs: (path?: string) =>
    request<BackupDirs>(`/api/backup/dirs${path ? `?path=${encodeURIComponent(path)}` : ""}`),
};

const db = (database: string) => encodeURIComponent(database);

export const catalogsApi = {
  state: () => request<CatalogsState>("/api/catalogs"),
  create: (body: CatalogCreate) =>
    request<CatalogsState>("/api/catalogs", { method: "POST", body: JSON.stringify(body) }),
  update: (database: string, body: CatalogUpdate) =>
    request<CatalogsState>(`/api/catalogs/${db(database)}`, { method: "PATCH", body: JSON.stringify(body) }),
  remove: (database: string, backup = true) =>
    request<CatalogsState>(`/api/catalogs/${db(database)}?backup=${backup}`, { method: "DELETE" }),
  /** Number of prompts stored in a catalog (asked before its type hides them). */
  prompts: (database: string) => request<{ prompts: number }>(`/api/catalogs/${db(database)}/prompts`),
  switch: (database: string) =>
    request<CatalogsState>("/api/catalogs/switch", { method: "POST", body: JSON.stringify({ database }) }),
  tagPreview: (target: string, source: string) =>
    request<TagPreview[]>(`/api/catalogs/${db(target)}/tags-from/${db(source)}`),
  tagTransfer: (target: string, source: string, exclude: string[]) =>
    request<TagTransferResult>(`/api/catalogs/${db(target)}/tags-from/${db(source)}`, {
      method: "POST",
      body: JSON.stringify({ exclude }),
    }),
};

export const dbMaintenanceApi = {
  /** Maintain the catalog in `database` now (prune, vacuum, analyse). */
  start: (database: string) => request<CatalogJob>(`/api/maintenance/${db(database)}`, { method: "POST" }),
};
