import { request } from "@yamm/ui";
import type {
  CatalogFolder,
  CatalogStats,
  Filters,
  ImagePage,
  SyncJob,
  Tag,
  MaintenanceJob,
  TaggingResult,
  Upscale,
  UpscaleJob,
  UpscaleOptions,
} from "./types";

function searchParams(filters: Filters, offset: number, limit: number): string {
  const params = new URLSearchParams();
  filters.tags.forEach((t) => params.append("tags", t));
  filters.colors.forEach((c) => params.append("colors", String(c)));
  params.set("match", filters.match);
  params.set("children", String(filters.children));
  params.set("min_rating", String(filters.minRating));
  params.set("rejected", String(filters.rejected));
  params.set("order", filters.order);
  params.set("missing", filters.missing);
  if (filters.folder) params.set("folder", filters.folder);
  params.set("offset", String(offset));
  params.set("limit", String(limit));
  return params.toString();
}

export const catalogApi = {
  images: (filters: Filters, offset: number, limit: number) =>
    request<ImagePage>(`/api/catalog/images?${searchParams(filters, offset, limit)}`),
  tags: () => request<Tag[]>("/api/catalog/tags"),
  folders: () => request<CatalogFolder[]>("/api/catalog/folders"),
  stats: () => request<CatalogStats>("/api/catalog/stats"),
  startSync: () => request<SyncJob>("/api/catalog/sync", { method: "POST" }),
  sync: (id: string) => request<SyncJob>(`/api/catalog/sync/${id}`),
  createTag: (path: string) =>
    request<Tag[]>("/api/catalog/tags", { method: "POST", body: JSON.stringify({ path }) }),
  renameTag: (id: number, name: string) =>
    request<Tag[]>(`/api/catalog/tags/${id}`, { method: "PATCH", body: JSON.stringify({ name }) }),
  deleteTag: (id: number) => request<Tag[]>(`/api/catalog/tags/${id}`, { method: "DELETE" }),
  tagging: (imageIds: number[], add: string[], remove: number[] = []) =>
    request<TaggingResult>("/api/catalog/tagging", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, add, remove }),
    }),
};

export const maintenanceApi = {
  start: (thumbnails = true) =>
    request<MaintenanceJob>("/api/catalog/maintenance", {
      method: "POST",
      body: JSON.stringify({ thumbnails }),
    }),
  latest: () => request<MaintenanceJob | null>("/api/catalog/maintenance"),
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

export const catalogThumbnailUrl = (id: number, size = 256) =>
  `/api/catalog/images/${id}/thumbnail?size=${size}`;
export const catalogFileUrl = (id: number) => `/api/catalog/images/${id}/file`;
