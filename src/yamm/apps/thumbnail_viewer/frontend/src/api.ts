import { request } from "@yamm/ui";
import type { CatalogFolder, CatalogStats, Filters, ImagePage, SyncJob, Tag } from "./types";

function searchParams(filters: Filters, offset: number, limit: number): string {
  const params = new URLSearchParams();
  filters.tags.forEach((t) => params.append("tags", t));
  filters.colors.forEach((c) => params.append("colors", String(c)));
  params.set("match", filters.match);
  params.set("children", String(filters.children));
  params.set("min_rating", String(filters.minRating));
  params.set("rejected", String(filters.rejected));
  params.set("order", filters.order);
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
};

export const catalogThumbnailUrl = (id: number, size = 256) =>
  `/api/catalog/images/${id}/thumbnail?size=${size}`;
export const catalogFileUrl = (id: number) => `/api/catalog/images/${id}/file`;
