/** Catalog images: listing, editing, tags, pasting, undo, collections and their files. */

import { request } from "@yamm/ui";
import type {
  AlbumSort,
  Cameras,
  CatalogFolder,
  CatalogImage,
  CatalogJob,
  CatalogStats,
  Collection,
  DeletePreview,
  DeleteResult,
  DetachResult,
  ExportTarget,
  Filters,
  FolderRemoval,
  ImageEdit,
  ImageMeta,
  ImagePage,
  MaintenanceJob,
  MetadataClipboard,
  PairJoinResult,
  PasteOptions,
  PasteResult,
  Playback,
  RestoreResult,
  SemanticPage,
  SimilarPage,
  Tag,
  TaggingResult,
  UndoEntry,
  UndoResult,
} from "../types";
import { undoable, withUndoGroup } from "../undo";
import { exactTexts, exportBody, filterBody } from "./body.ts";

/** Ids per request of the bulk actions (the server takes at most 10 000). */
export const ID_CHUNK = 5000;

/** Call `call` for `ids` in chunks, one after another, and merge the results. */
export async function inChunks<T>(ids: number[], call: (chunk: number[]) => Promise<T>, merge: (a: T, b: T) => T): Promise<T> {
  let result: T = await call(ids.slice(0, ID_CHUNK));
  for (let start = ID_CHUNK; start < ids.length; start += ID_CHUNK) {
    result = merge(result, await call(ids.slice(start, start + ID_CHUNK)));
  }
  return result;
}

/** Merge per-image results; the tag tree of the last call is the current one. */
const mergeImages = <T extends { images: Record<string, unknown>; tags: Tag[] }>(a: T, b: T): T => ({
  ...b,
  images: { ...a.images, ...b.images },
});

function pasteChunk(imageIds: number[], copied: MetadataClipboard, options: PasteOptions, group: string) {
  return request<PasteResult>(withUndoGroup("/api/catalog/images/paste", group), {
    method: "POST",
    body: JSON.stringify({
      image_ids: imageIds,
      rating: options.rating ? copied.rating : null,
      rejected: options.rejected ? copied.rejected : null,
      color_labels: options.labels ? copied.color_labels : null,
      tags: options.tags ? copied.tags : null,
      texts: options.texts ? exactTexts(copied.texts ?? {}) : null,
      replace: options.replace,
    }),
  });
}

export const catalogApi = {
  // The filter goes in a POST body: a long list of files (`paths`) does not fit a URL.
  /** One page of the filtered images; the next pages are not counted again. */
  images: (filters: Filters, offset: number, limit: number) =>
    request<ImagePage>("/api/catalog/images", {
      method: "POST",
      body: JSON.stringify({ filter: filterBody(filters), order: filters.order, limit, offset, count: offset === 0 }),
    }),
  /** The ids of all images matching the filter, in the order the grid shows them. */
  imageIds: (filters: Filters) =>
    request<{ ids: number[] }>(`/api/catalog/images/ids?order=${filters.order}`, {
      method: "POST",
      body: JSON.stringify(filterBody(filters)),
    }).then((r) => r.ids),
  /** One page of the filtered images nearest to `filters.content` or to `filters.contentLike`. */
  semantic: (filters: Filters, offset: number, limit: number) =>
    request<SemanticPage>("/api/catalog/images/semantic", {
      method: "POST",
      body: JSON.stringify({
        filter: filterBody(filters),
        ...(filters.contentLike ? { like: filters.contentLike.id } : { q: filters.content.trim() }),
        limit,
        offset,
      }),
    }),
  similar: (id: number, maxDistance: number, rejected: Pick<Filters, "rejected" | "rejectedOnly">) =>
    request<SimilarPage>(
      `/api/catalog/images/${id}/similar?max_distance=${maxDistance}` +
        `&rejected=${rejected.rejected}&rejected_only=${rejected.rejectedOnly}`,
    ),
  tags: () => request<Tag[]>("/api/catalog/tags"),
  cameras: () => request<Cameras>("/api/catalog/cameras"),
  folders: () => request<CatalogFolder[]>("/api/catalog/folders"),
  stats: () => request<CatalogStats>("/api/catalog/stats"),
  importDarktable: () => request<CatalogJob>("/api/catalog/import/darktable", { method: "POST" }),
  importFolder: (folder: string, recursive: boolean) =>
    request<CatalogJob>("/api/catalog/import/folder", {
      method: "POST",
      body: JSON.stringify({ folder, recursive }),
    }),
  /** Read prompt sidecars of `folder` (default: every catalog folder). */
  importPrompts: (folder: string | null = null, recursive = true) =>
    request<CatalogJob>("/api/catalog/import/prompts", {
      method: "POST",
      body: JSON.stringify({ folder, recursive }),
    }),
  playback: (id: number) => request<Playback>(`/api/catalog/images/${id}/playback`),
  /** Replace a video by a browser-playable MP4 (a background job; the old file goes into the trash). */
  startPlayback: (id: number) => request<Playback>(`/api/catalog/images/${id}/playback`, { method: "POST" }),
  /** Make the frame at `seconds` the video's poster (`null`: YAMM chooses it). */
  setPoster: (id: number, seconds: number | null) =>
    request<{ poster_time: number | null }>(`/api/catalog/images/${id}/poster`, {
      method: "PUT",
      body: JSON.stringify({ seconds }),
    }),
  cancelPlayback: (id: number) => request<Playback>(`/api/catalog/images/${id}/playback/cancel`, { method: "POST" }),
  job: (id: string) => request<CatalogJob>(`/api/catalog/jobs/${id}`),
  jobs: (kind: string) => request<CatalogJob[]>(`/api/catalog/jobs?kind=${encodeURIComponent(kind)}`),
  /** Set rating, reject flag, labels or texts (undoable). */
  editImages: (imageIds: number[], edit: ImageEdit) =>
    undoable((group) =>
      inChunks(
        imageIds,
        (chunk) =>
          request<Record<string, ImageMeta>>(withUndoGroup("/api/catalog/images", group), {
            method: "PATCH",
            body: JSON.stringify({ image_ids: chunk, ...edit }),
          }),
        (a, b) => ({ ...a, ...b }),
      ),
    ),
  /** Paste the chosen parts of copied metadata onto images (undoable). */
  paste: (imageIds: number[], copied: MetadataClipboard, options: PasteOptions) =>
    undoable((group) => inChunks(imageIds, (chunk) => pasteChunk(chunk, copied, options, group), mergeImages)),
  /** Remove images from the catalog; files stay. */
  /** What removing `folder` from the catalog would take (nothing changes). */
  removeFolderPreview: (folder: string) =>
    request<FolderRemoval>("/api/catalog/folder/remove/preview", {
      method: "POST",
      body: JSON.stringify({ folder }),
    }),
  /** Remove every catalog image below `folder` and stop watching it; the files stay (undoable). */
  removeFolder: (folder: string) =>
    undoable((group) =>
      request<FolderRemoval>(withUndoGroup("/api/catalog/folder/remove", group), {
        method: "POST",
        body: JSON.stringify({ folder }),
      }),
    ),
  /** Remove images from the catalog; files stay (undoable). */
  removeImages: (imageIds: number[]) =>
    undoable((group) =>
      inChunks(
        imageIds,
        (chunk) =>
          request<{ removed: number }>(withUndoGroup("/api/catalog/images/remove", group), {
            method: "POST",
            body: JSON.stringify({ image_ids: chunk }),
          }),
        (a, b) => ({ removed: a.removed + b.removed }),
      ),
    ),
  /** Remove every image whose file is missing from the catalog; files are not touched (undoable). */
  removeMissing: () =>
    undoable((group) =>
      request<{ removed: number }>(withUndoGroup("/api/catalog/images/remove-missing", group), { method: "POST" }),
    ),
  /** The files deleting these images would move (nothing changes). */
  deletePreview: (imageIds: number[], withOriginals = false) =>
    request<DeletePreview>("/api/catalog/images/delete/preview", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, with_originals: withOriginals }),
    }),
  /** Move image files with their sidecars into the trash folder (originals of upscaled ones optionally). */
  deleteImages: (imageIds: number[], withOriginals = false) =>
    request<DeleteResult>("/api/catalog/images/delete", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, with_originals: withOriginals }),
    }),
  /** Show the original again; the upscaled files go into the trash folder. */
  restoreOriginal: (imageIds: number[]) =>
    request<RestoreResult>("/api/catalog/images/restore-original", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
  /** Split RAW+JPEG pairs: each JPEG becomes an entry of its own. */
  detachCompanion: (imageIds: number[]) =>
    request<DetachResult>("/api/catalog/images/detach-companion", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
  /** Join the entries of a RAW file and its JPEG (same folder and name) to one pair. */
  joinPair: (imageIds: [number, number]) =>
    request<PairJoinResult>("/api/catalog/images/join-pair", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
  /** Fresh state of loaded images (e.g. after upscaling switched their file). */
  byId: (ids: number[]) =>
    request<Record<string, CatalogImage>>(`/api/catalog/images/by-id?${ids.map((id) => `ids=${id}`).join("&")}`),
  exportXmp: (target: ExportTarget) =>
    request<CatalogJob>("/api/catalog/export/xmp", { method: "POST", body: JSON.stringify(exportBody(target)) }),
  /** Fetch the JSON export and hand it to the browser as a download. */
  exportJson: async (target: ExportTarget) => {
    const response = await fetch("/api/catalog/export/json", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(exportBody(target)),
    });
    if (!response.ok) throw new Error(`Export fehlgeschlagen: ${response.status} ${await response.text()}`);
    const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1];
    const url = URL.createObjectURL(await response.blob());
    const link = Object.assign(document.createElement("a"), { href: url, download: name ?? "yamm-export.json" });
    link.click();
    URL.revokeObjectURL(url);
  },
  createTag: (path: string) =>
    request<Tag[]>("/api/catalog/tags", { method: "POST", body: JSON.stringify({ path }) }),
  renameTag: (id: number, name: string) =>
    request<Tag[]>(`/api/catalog/tags/${id}`, { method: "PATCH", body: JSON.stringify({ name }) }),
  deleteTag: (id: number) => request<Tag[]>(`/api/catalog/tags/${id}`, { method: "DELETE" }),
  setSynonyms: (id: number, synonyms: string[]) =>
    request<Tag[]>(`/api/catalog/tags/${id}/synonyms`, { method: "PUT", body: JSON.stringify({ synonyms }) }),
  mergeTag: (id: number, into: number) =>
    request<Tag[]>(`/api/catalog/tags/${id}/merge`, { method: "POST", body: JSON.stringify({ into }) }),
  /** Add and/or remove tags on images (undoable). */
  tagging: (imageIds: number[], add: string[], remove: number[] = []) =>
    undoable((group) =>
      inChunks(
        imageIds,
        (chunk) =>
          request<TaggingResult>(withUndoGroup("/api/catalog/tagging", group), {
            method: "POST",
            body: JSON.stringify({ image_ids: chunk, add, remove }),
          }),
        mergeImages,
      ),
    ),
};

/** The history of changes that can be taken back (`/api/catalog/undo`). */
export const undoApi = {
  history: (limit = 50) => request<UndoEntry[]>(`/api/catalog/undo?limit=${limit}`),
  undo: (id: number) => request<UndoResult>(`/api/catalog/undo/${id}`, { method: "POST" }),
  undoGroup: (group: string) =>
    request<UndoResult>(`/api/catalog/undo/group/${encodeURIComponent(group)}`, { method: "POST" }),
};

export const maintenanceApi = {
  start: (thumbnails = true) =>
    request<MaintenanceJob>("/api/catalog/maintenance", {
      method: "POST",
      body: JSON.stringify({ thumbnails }),
    }),
  latest: () => request<MaintenanceJob | null>("/api/catalog/maintenance"),
};

const albumRequest = <T>(id: number, action: string, body: object) =>
  request<T>(`/api/catalog/collections/${id}/${action}`, { method: "POST", body: JSON.stringify(body) });

export const collectionsApi = {
  list: () => request<Collection[]>("/api/catalog/collections"),
  save: (name: string, filter: Partial<Filters>, overwrite = false) =>
    request<Collection>("/api/catalog/collections", {
      method: "POST",
      body: JSON.stringify({ name, filter, overwrite }),
    }),
  update: (id: number, change: { name?: string; filter?: Partial<Filters>; slideshow?: object | null }) =>
    request<Collection>(`/api/catalog/collections/${id}`, { method: "PATCH", body: JSON.stringify(change) }),
  remove: (id: number) => request<void>(`/api/catalog/collections/${id}`, { method: "DELETE" }),
  /** Make an album of `imageIds` in this order (409: the name exists). */
  createAlbum: (name: string, imageIds: number[]) =>
    request<Collection>("/api/catalog/collections", {
      method: "POST",
      body: JSON.stringify({ name, image_ids: imageIds }),
    }),
  /** Append images to an album; those it has already keep their place. */
  addImages: (id: number, imageIds: number[]) =>
    albumRequest<{ collection: Collection; added: number; present: number }>(id, "images", { image_ids: imageIds }),
  /** Take images out of an album; they stay in the catalog. */
  takeImages: (id: number, imageIds: number[]) =>
    albumRequest<Collection>(id, "images/remove", { image_ids: imageIds }),
  /** Move images of an album before `beforeId` (`null`: to the end). */
  moveImages: (id: number, imageIds: number[], beforeId: number | null) =>
    albumRequest<Collection>(id, "move", { image_ids: imageIds, before_id: beforeId }),
  /** Write the order of the whole album anew. */
  sortAlbum: (id: number, by: AlbumSort) => albumRequest<Collection>(id, "sort", { by }),
};

export const MISSING_LIST_URL = "/api/catalog/missing.txt";

/**
 * The `file` argument of the URLs below: name and size of the image's file, so browsers fetch
 * anew once the image shows another file or its file was rewritten (repaired).
 */
export const fileKey = (img: { filename: string; file_size: number | null }) =>
  img.file_size != null ? `${img.filename}:${img.file_size}` : img.filename;

/** `fileKey` of a thumbnail: it changes with the poster frame a video's thumbnail shows, too. */
export const thumbKey = (img: { filename: string; file_size: number | null; poster_time?: number | null }) =>
  img.poster_time != null ? `${fileKey(img)}@${img.poster_time}` : fileKey(img);

/** `file` (see `fileKey`) makes browsers fetch anew once the image shows another file. */
export const catalogThumbnailUrl = (id: number, size = 256, file?: string) =>
  `/api/catalog/images/${id}/thumbnail?size=${size}${file ? `&f=${encodeURIComponent(file)}` : ""}`;

export const catalogFileUrl = (id: number, file?: string) =>
  `/api/catalog/images/${id}/file${file ? `?f=${encodeURIComponent(file)}` : ""}`;

/**
 * What the browser can show of the image: its file, a rendered copy of a PSD, TIFF or RAW file,
 * or the JPEG of a RAW+JPEG pair (`raw`: the RAW file's own preview instead).
 */
export const catalogDisplayUrl = (id: number, file?: string, raw = false) =>
  `/api/catalog/images/${id}/file?display=true${raw ? "&raw=true" : ""}${file ? `&f=${encodeURIComponent(file)}` : ""}`;
