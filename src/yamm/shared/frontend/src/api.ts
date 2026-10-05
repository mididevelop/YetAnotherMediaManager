import type { DirEntry, FileInfo } from "./types";

/** Fetch JSON, turning FastAPI error responses into exceptions with their `detail`. */
export async function request<T>(url: string, init?: RequestInit): Promise<T> {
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

export const query = (params: Record<string, string | number>) =>
  new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString();

/** Shared media endpoints (`yamm.shared.media_api`). */
export const mediaApi = {
  roots: () => request<DirEntry[]>("/api/dirs"),
  dirs: (path: string) => request<DirEntry[]>(`/api/dirs?${query({ path })}`),
  images: (path: string) => request<FileInfo[]>(`/api/images?${query({ path })}`),
};

export const thumbnailUrl = (path: string, size = 320) =>
  `/api/thumbnail?${query({ path, size })}`;
export const imageUrl = (path: string) => `/api/image?${query({ path })}`;
