import type { Job, Match, Stats, TrashResult } from "./types";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail : `HTTP ${response.status}`);
  }
  return response.json() as Promise<T>;
}

const query = (params: Record<string, string | number>) =>
  new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString();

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

export const thumbnailUrl = (path: string, size = 320) =>
  `/api/thumbnail?${query({ path, size })}`;
export const imageUrl = (path: string) => `/api/image?${query({ path })}`;
