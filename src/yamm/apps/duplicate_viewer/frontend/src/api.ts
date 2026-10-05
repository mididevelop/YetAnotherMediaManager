import { query, request } from "@yamm/ui";
import type { Job, Match, Stats, TrashResult } from "./types";

export const api = {
  stats: () => request<Stats>("/api/stats"),
  jobs: () => request<Job[]>("/api/jobs"),
  job: (id: string) => request<Job>(`/api/jobs/${id}`),
  scan: (folder: string, recursive: boolean, minSimilarity: number) =>
    request<Job>("/api/scan", {
      method: "POST",
      body: JSON.stringify({ folder, recursive, min_similarity: minSimilarity }),
    }),
  similar: (path: string, maxDistance: number) =>
    request<Match[]>(`/api/duplicates?${query({ path, max_distance: maxDistance, limit: 50 })}`),
  trash: (paths: string[]) =>
    request<TrashResult>("/api/trash", { method: "POST", body: JSON.stringify({ paths }) }),
};
