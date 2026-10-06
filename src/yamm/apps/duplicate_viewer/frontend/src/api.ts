import { query, request } from "@yamm/ui";
import type { AppLink, CatalogFolder, CatalogScope, CatalogTag, Job, Match, Stats, TrashResult } from "./types";

/** What to scan: a folder below the roots or a catalog selection. */
export type ScanSource = { folder: string } | { catalog: CatalogScope };

export const api = {
  stats: () => request<Stats>("/api/stats"),
  links: () => request<{ thumbnail_viewer: AppLink }>("/api/links"),
  jobs: () => request<Job[]>("/api/jobs"),
  job: (id: string) => request<Job>(`/api/jobs/${id}`),
  scan: (source: ScanSource, recursive: boolean, minSimilarity: number) =>
    request<Job>("/api/scan", {
      method: "POST",
      body: JSON.stringify(
        "folder" in source
          ? { folder: source.folder, recursive, min_similarity: minSimilarity }
          : { catalog: { ...source.catalog, recursive }, min_similarity: minSimilarity },
      ),
    }),
  catalogFolders: () => request<CatalogFolder[]>("/api/catalog/folders"),
  catalogTags: () => request<CatalogTag[]>("/api/catalog/tags"),
  similar: (path: string, maxDistance: number) =>
    request<Match[]>(`/api/duplicates?${query({ path, max_distance: maxDistance, limit: 50 })}`),
  trash: (paths: string[]) =>
    request<TrashResult>("/api/trash", { method: "POST", body: JSON.stringify({ paths }) }),
};

/** The thumbnail viewer's catalog showing exactly these files. */
export function catalogUrl(link: AppLink, paths: string[]): string {
  const base = link.url ?? `${window.location.protocol}//${window.location.hostname}:${link.port}`;
  const params = new URLSearchParams();
  paths.forEach((p) => params.append("path", p));
  return `${base}/?${params}`;
}

/**
 * Catalog scope preset by a link from the thumbnail viewer
 * (`?catalog_folder=…&tag=…&match=any`), or `null` without such parameters.
 */
export function scopeFromUrl(search: string): CatalogScope | null {
  const params = new URLSearchParams(search);
  if (!params.has("catalog_folder") && !params.has("tag")) return null;
  return {
    folder: params.get("catalog_folder"),
    tags: params.getAll("tag"),
    match_all: params.get("match") !== "any",
  };
}
