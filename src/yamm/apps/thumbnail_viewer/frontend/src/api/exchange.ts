/** Exchange archives: pack images with their sidecars into a zip, import one (`specs/austausch.md`). */

import { HttpError, request } from "@yamm/ui";
import type { CatalogJob, ExchangeUpload, ExportTarget } from "../types";
import { exportBody } from "./body.ts";

/** The detail of a FastAPI error response, or the status. */
function errorOf(xhr: XMLHttpRequest): HttpError {
  let detail: unknown = null;
  try {
    detail = (JSON.parse(xhr.responseText) as { detail?: unknown }).detail;
  } catch {
    // no JSON
  }
  return new HttpError(typeof detail === "string" ? detail : `HTTP ${xhr.status || "Netzwerkfehler"}`, xhr.status);
}

export const exchangeApi = {
  /** Pack the images as a catalog job (`zip-export`); `originals`: with the originals of upscaled images. */
  exportZip: (target: ExportTarget, originals: boolean) =>
    request<CatalogJob>("/api/exchange/export", {
      method: "POST",
      body: JSON.stringify({ ...exportBody(target), originals }),
    }),
  /** Where the finished zip of an export job is downloaded. */
  exportFileUrl: (jobId: string) => `/api/exchange/export/${encodeURIComponent(jobId)}/file`,
  /** Upload an archive (the file is the request body); `onProgress` gets the sent share (0–1). */
  upload: (file: File, onProgress?: (share: number) => void, signal?: AbortSignal) =>
    new Promise<ExchangeUpload>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `/api/exchange/uploads?${new URLSearchParams({ name: file.name })}`);
      xhr.setRequestHeader("Content-Type", "application/zip");
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) onProgress?.(event.loaded / event.total);
      };
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText) as ExchangeUpload);
        else reject(errorOf(xhr));
      };
      xhr.onerror = () => reject(errorOf(xhr));
      xhr.onabort = () => reject(new DOMException("abgebrochen", "AbortError"));
      signal?.addEventListener("abort", () => xhr.abort());
      xhr.send(file);
    }),
  /** Unpack an uploaded archive into `folder` (or its new sub-folder `subfolder`) as a catalog job (`zip-import`). */
  importZip: (upload: string, folder: string, subfolder: string | null) =>
    request<CatalogJob>("/api/exchange/import", {
      method: "POST",
      body: JSON.stringify({ upload, folder, subfolder }),
    }),
};
