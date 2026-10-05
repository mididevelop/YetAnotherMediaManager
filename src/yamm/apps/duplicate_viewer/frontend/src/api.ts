import { query, request } from "@yamm/ui";
import type { CatalogFolder, CatalogScope, CatalogTag, Job, Match, Stats, TrashResult } from "./types";

/** What to scan: a folder below the roots or a catalog selection. */
export type ScanSource = { folder: string } | { catalog: CatalogScope };

export const api = {
  stats: () => request<Stats>("/api/stats"),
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
