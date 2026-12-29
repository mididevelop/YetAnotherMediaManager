/** New media from catalog images: GIF joins, image videos and upscaling. */

import { request } from "@yamm/ui";
import { effectiveFade, type ImageVideoSettings } from "../imagevideo/settings";
import type {
  GifMergeJob,
  GifProposal,
  ImageVideoJob,
  ImageVideoPreview,
  Upscale,
  UpscaleJob,
  UpscaleOptions,
  VideoUpscaleJob,
  VideoUpscaleOptions,
} from "../types";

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
    ...settings,
    seconds_per_image: pace === "seconds" ? secondsPerImage : null,
    transition: fade === null ? "cut" : "fade",
    ...(fade === null ? {} : { fade_seconds: fade }),
    name: name?.trim() || null,
  });
}

/** Videos from catalog images: image sequences and slideshows (`specs/bildvideo.md`). */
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

/** Upscaling catalog videos with Video2X (catalogs of type "KI-Bilder" and "Digital Art"). */
export const videoUpscaleApi = {
  options: () => request<VideoUpscaleOptions>("/api/upscale/videos/options"),
  /** `maxSide`: one of the offered `sides` (default: the largest). */
  start: (imageIds: number[], maxSide?: number) =>
    request<VideoUpscaleJob>("/api/upscale/videos", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, max_side: maxSide ?? null }),
    }),
  job: (id: string) => request<VideoUpscaleJob>(`/api/upscale/videos/${id}`),
};
