import type { DirEntry, ExifInfo, FileInfo } from "./types";

/** Fetch JSON, turning FastAPI error responses into exceptions with their `detail`. */
/** A failed API request; `status` is the HTTP status code. */
export class HttpError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new HttpError(typeof detail === "string" ? detail : `HTTP ${response.status}`, response.status);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const query = (params: Record<string, string | number>) =>
  new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString();

/** Shared media endpoints (`yamm.shared.media_api`). */
export const mediaApi = {
  roots: () => request<DirEntry[]>("/api/dirs"),
  dirs: (path: string) => request<DirEntry[]>(`/api/dirs?${query({ path })}`),
  images: (path: string) => request<FileInfo[]>(`/api/images?${query({ path })}`),
  exif: (path: string) => request<ExifInfo>(`/api/exif?${query({ path })}`),
};

export const thumbnailUrl = (path: string, size = 320) =>
  `/api/thumbnail?${query({ path, size })}`;
export const imageUrl = (path: string) => `/api/image?${query({ path })}`;
/** What the browser can show of `path`: the file, or a rendered copy of a PSD or TIFF image. */
export const displayUrl = (path: string) => `/api/image?${query({ path, display: "true" })}`;
