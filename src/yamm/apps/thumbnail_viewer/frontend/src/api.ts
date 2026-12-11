import { request } from "@yamm/ui";
import { effectiveFade, type ImageVideoSettings } from "./imagevideo/settings";
import { undoable, withUndoGroup } from "./undo";
import type {
  About,
  JobDetail,
  JobsOverview,
  Playback,
  CatalogFolder,
  CatalogImage,
  CatalogJob,
  ExportTarget,
  ImageEdit,
  ImageMeta,
  CatalogStats,
  Filters,
  ImagePage,
  Tag,
  UndoEntry,
  UndoResult,
  TagPreview,
  TagTransferResult,
  MaintenanceJob,
  PromptDetail,
  PromptPage,
  PromptQuery,
  PromptStats,
  OrphanTrashResult,
  ScanMatch,
  UnlinkedPage,
  SearchStats,
  TagSuggestions,
  ImageTagSuggestions,
  Taste,
  Topic,
  Topics,
  SeriesOutliers,
  CaptionStatus,
  ConversionJob,
  PromptSuggestion,
  PromptTarget,
  CaptionOptions,
  CaptionJob,
  GifMergeJob,
  ImageVideoJob,
  ImageVideoPreview,
  GifProposal,
  SemanticPage,
  SimilarPage,
  BackupDirs,
  BackupOptions,
  BackupState,
  Status,
  CatalogCreate,
  CatalogsState,
  CatalogUpdate,
  DuplicateJob,
  DuplicateStats,
  DuplicateScope,
  DeletePreview,
  DeleteResult,
  RestoreResult,
  DetachResult,
  PairJoinResult,
  Collection,
  MetadataClipboard,
  PasteOptions,
  PasteResult,
  Cameras,
  TextFields,
  TaggingResult,
  SeriesDetection,
  SeriesDetectOptions,
  SeriesInfo,
  SeriesIssueCounts,
  SeriesPage,
  SeriesQuery,
  SeriesProposal,
  Upscale,
  UpscaleJob,
  UpscaleOptions,
  WatchState,
  MoveTarget,
  MovePreview,
  FolderDeletePreview,
  FolderRemoval,
  SplitPreview,
  SplitRequest,
} from "./types";

/** Start of the day after `day` (`YYYY-MM-DD`): the exclusive end of a date range. */
function dayAfter(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  const next = new Date(Date.UTC(y, m - 1, d + 1));
  return `${next.toISOString().slice(0, 10)}T00:00:00`;
}

/** Date range as `taken_from` (inclusive) / `taken_to` (exclusive) local times. */
function dateRange(filters: Filters): { taken_from: string | null; taken_to: string | null } {
  return {
    taken_from: filters.takenFrom ? `${filters.takenFrom}T00:00:00` : null,
    taken_to: filters.takenTo ? dayAfter(filters.takenTo) : null,
  };
}

/** Every text field with its copied value ("" clears it), for an exact paste. */
function exactTexts(texts: Partial<TextFields>): Record<string, string> {
  const keys: (keyof TextFields)[] = ["title", "description", "creator", "publisher", "rights", "notes"];
  return Object.fromEntries(keys.map((k) => [k, texts[k] ?? ""]));
}

/** The filter in the shape of the API's `FilterIn`. */
function filterBody(filters: Filters) {
  return {
    tags: filters.tags,
    match: filters.match,
    children: filters.children,
    exclude_tags: filters.excludeTags,
    untagged: filters.untagged,
    min_rating: filters.minRating,
    rating_op: filters.ratingOp,
    rejected: filters.rejected,
    rejected_only: filters.rejectedOnly,
    colors: filters.colors,
    color_match: filters.colorMatch,
    filename: filters.filename.trim() || null,
    folder: filters.folder,
    recursive: false,
    missing: filters.missing,
    damaged: filters.damaged,
    media: filters.media === "all" ? null : filters.media,
    extension: filters.extension || null,
    prompt: filters.prompt.trim() || null,
    prompt_hash: filters.promptHash,
    has_prompt: filters.hasPrompt === "any" ? null : filters.hasPrompt === "yes",
    has_suggestion: filters.hasSuggestion === "any" ? null : filters.hasSuggestion === "yes",
    paths: filters.paths,
    camera: filters.camera,
    lens: filters.lens,
    focal_from: filters.focalFrom,
    focal_to: filters.focalTo,
    aperture_from: filters.apertureFrom,
    aperture_to: filters.apertureTo,
    iso_from: filters.isoFrom,
    iso_to: filters.isoTo,
    exposure_from: filters.exposureFrom,
    exposure_to: filters.exposureTo,
    stack: filters.stackSeries,
    series_id: filters.series?.id ?? null,
    cluster_id: filters.cluster?.id ?? null,
    ...dateRange(filters),
  };
}

function exportBody(target: ExportTarget) {
  return "filter" in target ? { filter: filterBody(target.filter) } : { image_ids: target.image_ids };
}

/** The installed YAMM version (from the git tag, e.g. `0.2.0` or `0.2.1.dev3+g1a2b3c4`). */
export const versionApi = {
  get: () => request<{ version: string }>("/api/version"),
  /** Versions of YAMM, Python, the database, the AI models and libraries ("Über YAMM"). */
  about: () => request<About>("/api/about"),
};

/** Ids per request of the bulk actions (the server takes at most 10 000). */
export const ID_CHUNK = 5000;

/** Call `call` for `ids` in chunks, one after another, and merge the results. */
async function inChunks<T>(ids: number[], call: (chunk: number[]) => Promise<T>, merge: (a: T, b: T) => T): Promise<T> {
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

export const seriesApi = {
  /** One series per folder (with its sub-folders if `recursive`), by file name. */
  fromFolder: (folder: string, recursive: boolean) =>
    request<{ count: number }>("/api/catalog/series/folder", {
      method: "POST",
      body: JSON.stringify({ folder, recursive }),
    }),
  /** A page of all series (search, sort, kind filter). */
  list: (query: SeriesQuery, offset: number, limit: number) => {
    const params = new URLSearchParams({
      sort: query.sort,
      descending: String(query.descending),
      offset: String(offset),
      limit: String(limit),
    });
    if (query.q.trim()) params.set("q", query.q.trim());
    if (query.kind) params.set("kind", query.kind);
    if (query.issue) params.set("issue", query.issue);
    return request<SeriesPage>(`/api/catalog/series?${params}`);
  },
  /** How many series show each peculiarity. */
  issues: () => request<SeriesIssueCounts>("/api/catalog/series/issues"),
  /** Renumber series with gaps and give series without a valid cover one (`null`: all that need it). */
  repair: (seriesIds: number[] | null) =>
    request<{ count: number }>("/api/catalog/series/repair", {
      method: "POST",
      body: JSON.stringify({ series_ids: seriesIds }),
    }),
  /** Absorb series into the target (its name and cover stay). */
  merge: (targetId: number, seriesIds: number[]) =>
    request<SeriesInfo>("/api/catalog/series/merge", {
      method: "POST",
      body: JSON.stringify({ target_id: targetId, series_ids: seriesIds }),
    }),
  /** Dissolve several series; the images stay. */
  dissolveMany: (seriesIds: number[]) =>
    request<{ count: number }>("/api/catalog/series/dissolve", {
      method: "POST",
      body: JSON.stringify({ series_ids: seriesIds }),
    }),
  get: (id: number) => request<SeriesInfo>(`/api/catalog/series/${id}`),
  /** Make a series of the images (by capture time); they leave their old series. */
  create: (imageIds: number[], name: string | null = null) =>
    request<SeriesInfo>("/api/catalog/series", { method: "POST", body: JSON.stringify({ image_ids: imageIds, name }) }),
  change: (id: number, change: { name?: string; cover_id?: number }) =>
    request<SeriesInfo>(`/api/catalog/series/${id}`, { method: "PATCH", body: JSON.stringify(change) }),
  /** Dissolve a series; the images stay. */
  dissolve: (id: number) => request<{ count: number }>(`/api/catalog/series/${id}`, { method: "DELETE" }),
  /** Take images out of their series. */
  leave: (imageIds: number[]) =>
    request<{ count: number }>("/api/catalog/series/leave", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
  /** Put images and whole series into a series (they leave their old ones); `beforeId`: place before this member. */
  add: (id: number, add: { imageIds?: number[]; mergeIds?: number[]; beforeId?: number | null }) =>
    request<SeriesInfo>(`/api/catalog/series/${id}/add`, {
      method: "POST",
      body: JSON.stringify({ image_ids: add.imageIds ?? [], merge_ids: add.mergeIds ?? [], before_id: add.beforeId ?? null }),
    }),
  /** Move members of a series before another member (`null`: to the end). */
  move: (id: number, imageIds: number[], beforeId: number | null) =>
    request<SeriesInfo>(`/api/catalog/series/${id}/move`, {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, before_id: beforeId }),
    }),
  /** Split a series before a member: it and all after it become a new series. */
  split: (id: number, firstId: number, name: string | null) =>
    request<SeriesInfo>(`/api/catalog/series/${id}/split`, {
      method: "POST",
      body: JSON.stringify({ first_id: firstId, name }),
    }),
  /**
   * The images and every other image of the series they belong to; `inPlace`: a series'
   * images take the place of its first image, in series order (else they follow at the end).
   */
  stacks: async (imageIds: number[], inPlace = false): Promise<number[]> => {
    const found = await inChunks(
      imageIds,
      (chunk) =>
        request<{ image_ids: number[] }>("/api/catalog/series/stacks", {
          method: "POST",
          body: JSON.stringify({ image_ids: chunk, in_place: inPlace }),
        }),
      (a, b) => ({ image_ids: [...a.image_ids, ...b.image_ids] }),
    );
    return [...new Set(found.image_ids)];
  },
  /** Propose series among the filtered images that are in none (changes nothing). */
  detect: (filters: Filters, options: SeriesDetectOptions) =>
    request<SeriesDetection>("/api/catalog/series/detect", {
      method: "POST",
      body: JSON.stringify({
        filter: { ...filterBody(filters), stack: false, series_id: null },
        camera_gap: options.cameraGap,
        ai_gap: options.aiGap,
        check_ai_gap: options.checkAiGap,
        check_look: options.checkLook,
        max_distance: options.maxDistance,
        min_images: options.minImages,
      }),
    }),
  apply: (proposals: SeriesProposal[]) =>
    request<{ count: number }>("/api/catalog/series/apply", { method: "POST", body: JSON.stringify({ proposals }) }),
};

export const maintenanceApi = {
  start: (thumbnails = true) =>
    request<MaintenanceJob>("/api/catalog/maintenance", {
      method: "POST",
      body: JSON.stringify({ thumbnails }),
    }),
  latest: () => request<MaintenanceJob | null>("/api/catalog/maintenance"),
};

export const promptApi = {
  list: (query: PromptQuery, offset: number, limit: number) => {
    const params = new URLSearchParams({ order: query.order, offset: String(offset), limit: String(limit) });
    if (query.q.trim()) params.set("q", query.q.trim());
    if (query.favorites) params.set("favorites", "true");
    if (query.linkedOnly) params.set("linked", "true");
    return request<PromptPage>(`/api/prompts?${params}`);
  },
  get: (id: number) => request<PromptDetail>(`/api/prompts/${id}`),
  stats: () => request<PromptStats>("/api/prompts/stats"),
  unlinked: (offset: number, limit: number) =>
    request<UnlinkedPage>(`/api/prompts/unlinked?offset=${offset}&limit=${limit}`),
  /** Move the sidecars without any image into the trash (`dryRun`: only count them). */
  trashOrphans: (ids: number[] | null, dryRun = false) =>
    request<OrphanTrashResult>("/api/prompts/unlinked/trash", {
      method: "POST",
      body: JSON.stringify({ ids, dry_run: dryRun }),
    }),
  /** Converted prompts (SDXL, Midjourney, Flux) saved beside an image. */
  suggestions: (imageId: number) =>
    request<PromptSuggestion[]>(`/api/prompts/suggestions?image_id=${imageId}`),
  discardSuggestion: (id: number) => request<void>(`/api/prompts/suggestions/${id}`, { method: "DELETE" }),
  favorite: (hash: string, favorite: boolean) =>
    request<{ effective_hash: string; favorite: boolean }>(`/api/prompts/favorites/${hash}`, {
      method: favorite ? "PUT" : "DELETE",
    }),
};

export const collectionsApi = {
  list: () => request<Collection[]>("/api/catalog/collections"),
  save: (name: string, filter: Partial<Filters>, overwrite = false) =>
    request<Collection>("/api/catalog/collections", {
      method: "POST",
      body: JSON.stringify({ name, filter, overwrite }),
    }),
  update: (id: number, change: { name?: string; filter?: Partial<Filters> }) =>
    request<Collection>(`/api/catalog/collections/${id}`, { method: "PATCH", body: JSON.stringify(change) }),
  remove: (id: number) => request<void>(`/api/catalog/collections/${id}`, { method: "DELETE" }),
};

export const duplicatesApi = {
  stats: () => request<DuplicateStats>("/api/duplicates/stats"),
  /** Analyse the catalog images without a stored analysis (in the background). */
  analyse: () => request<DuplicateJob>("/api/duplicates/analyse", { method: "POST" }),
  jobs: () => request<DuplicateJob[]>("/api/duplicates/jobs"),
  job: (id: string) => request<DuplicateJob>(`/api/duplicates/jobs/${id}`),
  cancel: (id: string) => request<DuplicateJob>(`/api/duplicates/jobs/${id}/cancel`, { method: "POST" }),
  scan: (scope: DuplicateScope, minSimilarity: number, match: ScanMatch = "content") =>
    request<DuplicateJob>("/api/duplicates/scan", {
      method: "POST",
      body: JSON.stringify({
        filter: { ...filterBody(scope.filters), folder: null, folders: scope.folders, recursive: scope.recursive },
        min_similarity: minSimilarity,
        match,
      }),
    }),
  /** Make the images one variant group: the scan no longer pairs them with each other. */
  markVariants: (imageIds: number[]) =>
    request<{ group_id: number; images: number }>("/api/duplicates/variants", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
  /** Take the images out of their variant groups. */
  unmarkVariants: (imageIds: number[]) =>
    request<{ removed: number }>("/api/duplicates/variants/remove", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
};

export const searchApi = {
  stats: () => request<SearchStats>("/api/search/stats"),
  /** Analyse the catalog images not yet known to the search by content (in the background). */
  analyse: () => request<DuplicateJob>("/api/search/analyse", { method: "POST" }),
  jobs: () => request<DuplicateJob[]>("/api/search/jobs"),
  job: (id: string) => request<DuplicateJob>(`/api/search/jobs/${id}`),
  cancel: (id: string) => request<DuplicateJob>(`/api/search/jobs/${id}/cancel`, { method: "POST" }),
  /** Images of a series that look unlike the rest of it (analysed images only). */
  seriesOutliers: (seriesId: number) => request<SeriesOutliers>(`/api/search/series/${seriesId}/outliers`),
  /** The topics (clusters of images with alike content), biggest first. */
  topics: () => request<Topics>("/api/search/clusters"),
  /** Cluster the analysed images again (`count`: topics to look for, default by size). */
  rebuildTopics: (count: number | null) =>
    request<Topics>("/api/search/clusters", { method: "POST", body: JSON.stringify({ count }) }),
  /** Rename a topic (blank: named from the tags of its images again). */
  renameTopic: (id: number, name: string) =>
    request<Topic>(`/api/search/clusters/${id}`, { method: "PATCH", body: JSON.stringify({ name }) }),
  /** Give all images of a topic a tag (created if needed). */
  tagTopic: (id: number, path: string) =>
    request<{ path: string; added: number }>(`/api/search/clusters/${id}/tag`, {
      method: "POST",
      body: JSON.stringify({ path }),
    }),
  /** Learn the taste profile from ratings and rejects; probable rejects and favourites. */
  taste: () => request<Taste>("/api/search/taste"),
  /** Tags worth adding to these images: from similar tagged images and the content. */
  tagSuggestions: (imageIds: number[]) =>
    request<TagSuggestions>("/api/search/tag-suggestions", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
  /** Tags worth adding to each image on its own (at most `PER_IMAGE_CHUNK` images). */
  tagSuggestionsPerImage: (imageIds: number[]) =>
    request<ImageTagSuggestions>("/api/search/tag-suggestions/per-image", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
};

/** Images per request of the tag suggestions per image (the server takes at most 200). */
export const PER_IMAGE_CHUNK = 200;

export const captionApi = {
  status: () => request<CaptionStatus>("/api/captions/status"),
  /** Write titles and/or descriptions of catalog images in the background. */
  start: (imageIds: number[], options: CaptionOptions) =>
    request<CaptionJob>("/api/captions/jobs", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, ...options }),
    }),
  /** Let the model choose tags from the catalog's tags; shown among the tag suggestions. */
  proposeTags: (imageIds: number[], overwrite: boolean) =>
    request<CaptionJob>("/api/captions/tags", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, overwrite }),
    }),
  /** Convert the prompt of an image for other generators; saved as proposals. */
  convertPrompt: (imageId: number, targets: PromptTarget[]) =>
    request<ConversionJob>("/api/captions/prompts", {
      method: "POST",
      body: JSON.stringify({ image_id: imageId, targets }),
    }),
  conversion: (id: string) => request<ConversionJob>(`/api/captions/prompts/${id}`),
  jobs: () => request<CaptionJob[]>("/api/captions/jobs"),
  job: (id: string) => request<CaptionJob>(`/api/captions/jobs/${id}`),
  cancel: (id: string) => request<CaptionJob>(`/api/captions/jobs/${id}/cancel`, { method: "POST" }),
};

/** First or last frame of a GIF in the join dialog. */
export const gifFrameUrl = (id: number, which: "first" | "last", size = 320) =>
  `/api/catalog/gifjoin/${id}/frame?which=${which}&size=${size}`;

export const gifJoinApi = {
  /** Whether the experimental feature is switched on (`<GifJoin> Enabled`). */
  status: () => request<{ enabled: boolean }>("/api/catalog/gifjoin/status"),
  /** Propose the order in which the GIFs continue each other. */
  propose: (imageIds: number[]) =>
    request<GifProposal>("/api/catalog/gifjoin/propose", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
  /** Join the GIFs in this order into a new catalog image (background job). */
  start: (imageIds: number[], name?: string) =>
    request<GifMergeJob>("/api/catalog/gifjoin", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, name: name?.trim() || null }),
    }),
  job: (id: string) => request<GifMergeJob>(`/api/catalog/gifjoin/${id}`),
  cancel: (id: string) => request<GifMergeJob>(`/api/catalog/gifjoin/${id}/cancel`, { method: "POST" }),
};

/**
 * The request of a video from images: the ids, the dialog's settings and an optional name;
 * `manual` keeps the ids in the order given (sorted by hand).
 */
export interface ImageVideoRequest extends Omit<ImageVideoSettings, "order"> {
  imageIds: number[];
  order: ImageVideoSettings["order"] | "manual";
  name?: string;
}

function imageVideoBody(request_: ImageVideoRequest): string {
  const { imageIds, name, pace, secondsPerImage, transition: _transition, fadeSeconds: _fade, ...settings } = request_;
  const fade = effectiveFade(request_);
  return JSON.stringify({
    image_ids: imageIds,
    mode: "sequence",
    ...settings,
    seconds_per_image: pace === "seconds" ? secondsPerImage : null,
    transition: fade === null ? "cut" : "fade",
    ...(fade === null ? {} : { fade_seconds: fade }),
    name: name?.trim() || null,
  });
}

/** Videos from catalog images, one frame each (`specs/bildvideo.md`). */
export const imageVideoApi = {
  /** Whether videos can be made (the server has the `video` extra). */
  status: () => request<{ available: boolean }>("/api/image-video"),
  /** Images, frames, length and left-out images of a video of `request`. */
  preview: (request_: ImageVideoRequest) =>
    request<ImageVideoPreview>("/api/image-video/preview", { method: "POST", body: imageVideoBody(request_) }),
  /** Make the video (background job on the queue "Bildvideos"). */
  start: (request_: ImageVideoRequest) =>
    request<ImageVideoJob>("/api/image-video", { method: "POST", body: imageVideoBody(request_) }),
  job: (id: string) => request<ImageVideoJob>(`/api/image-video/${id}`),
  cancel: (id: string) => request<ImageVideoJob>(`/api/image-video/${id}/cancel`, { method: "POST" }),
};

export const watchApi = {
  state: () => request<WatchState>("/api/catalog/watch"),
  /** Watch `folder` and check it right away (imports it if it is not in the catalog). */
  add: (folder: string, recursive: boolean) =>
    request<WatchState>("/api/catalog/watch", { method: "POST", body: JSON.stringify({ folder, recursive }) }),
  remove: (id: number) => request<WatchState>(`/api/catalog/watch/${id}`, { method: "DELETE" }),
  check: () => request<WatchState>("/api/catalog/watch/check", { method: "POST" }),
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

export const MISSING_LIST_URL = "/api/catalog/missing.txt";

export const upscaleApi = {
  options: () => request<UpscaleOptions>("/api/upscale/options"),
  start: (imageIds: number[], model: string, scale: number) =>
    request<UpscaleJob>("/api/upscale", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, model, scale }),
    }),
  jobs: () => request<UpscaleJob[]>("/api/upscale"),
  ofImages: (ids: number[]) =>
    request<Record<string, Upscale[]>>(`/api/upscale/images?${ids.map((id) => `ids=${id}`).join("&")}`),
};

/** `file` (the image's file name) makes browsers fetch anew once the image shows another file. */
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
