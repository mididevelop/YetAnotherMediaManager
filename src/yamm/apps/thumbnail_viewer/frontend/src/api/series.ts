/** Series of images. */

import { request } from "@yamm/ui";
import type {
  Filters,
  SeriesDetection,
  SeriesDetectOptions,
  SeriesInfo,
  SeriesIssueCounts,
  SeriesPage,
  SeriesProposal,
  SeriesQuery,
} from "../types";
import { filterBody } from "./body.ts";
import { inChunks } from "./catalog.ts";

export const seriesApi = {
  /** One series per folder (with its sub-folders if `recursive`), by file name. */
  fromFolder: (folder: string, recursive: boolean) =>
    request<{ count: number }>("/api/catalog/series/folder", {
      method: "POST",
      body: JSON.stringify({ folder, recursive }),
    }),
  /** A page of all series (search, sort, kind filter). */
  list: (query: SeriesQuery, offset: number, limit: number) => {
    const params = new URLSearchParams({
      sort: query.sort,
      descending: String(query.descending),
      offset: String(offset),
      limit: String(limit),
    });
    if (query.q.trim()) params.set("q", query.q.trim());
    if (query.kind) params.set("kind", query.kind);
    if (query.issue) params.set("issue", query.issue);
    return request<SeriesPage>(`/api/catalog/series?${params}`);
  },
  /** How many series show each peculiarity. */
  issues: () => request<SeriesIssueCounts>("/api/catalog/series/issues"),
  /** Renumber series with gaps and give series without a valid cover one (`null`: all that need it). */
  repair: (seriesIds: number[] | null) =>
    request<{ count: number }>("/api/catalog/series/repair", {
      method: "POST",
      body: JSON.stringify({ series_ids: seriesIds }),
    }),
  /** Absorb series into the target (its name and cover stay). */
  merge: (targetId: number, seriesIds: number[]) =>
    request<SeriesInfo>("/api/catalog/series/merge", {
      method: "POST",
      body: JSON.stringify({ target_id: targetId, series_ids: seriesIds }),
    }),
  /** Dissolve several series; the images stay. */
  dissolveMany: (seriesIds: number[]) =>
    request<{ count: number }>("/api/catalog/series/dissolve", {
      method: "POST",
      body: JSON.stringify({ series_ids: seriesIds }),
    }),
  get: (id: number) => request<SeriesInfo>(`/api/catalog/series/${id}`),
  /** Make a series of the images (by capture time); they leave their old series. */
  create: (imageIds: number[], name: string | null = null) =>
    request<SeriesInfo>("/api/catalog/series", { method: "POST", body: JSON.stringify({ image_ids: imageIds, name }) }),
  change: (id: number, change: { name?: string; cover_id?: number }) =>
    request<SeriesInfo>(`/api/catalog/series/${id}`, { method: "PATCH", body: JSON.stringify(change) }),
  /** Dissolve a series; the images stay. */
  dissolve: (id: number) => request<{ count: number }>(`/api/catalog/series/${id}`, { method: "DELETE" }),
  /** Take images out of their series. */
  leave: (imageIds: number[]) =>
    request<{ count: number }>("/api/catalog/series/leave", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
  /** Put images and whole series into a series (they leave their old ones); `beforeId`: place before this member. */
  add: (id: number, add: { imageIds?: number[]; mergeIds?: number[]; beforeId?: number | null }) =>
    request<SeriesInfo>(`/api/catalog/series/${id}/add`, {
      method: "POST",
      body: JSON.stringify({ image_ids: add.imageIds ?? [], merge_ids: add.mergeIds ?? [], before_id: add.beforeId ?? null }),
    }),
  /** Move members of a series before another member (`null`: to the end). */
  move: (id: number, imageIds: number[], beforeId: number | null) =>
    request<SeriesInfo>(`/api/catalog/series/${id}/move`, {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, before_id: beforeId }),
    }),
  /** Split a series before a member: it and all after it become a new series. */
  split: (id: number, firstId: number, name: string | null) =>
    request<SeriesInfo>(`/api/catalog/series/${id}/split`, {
      method: "POST",
      body: JSON.stringify({ first_id: firstId, name }),
    }),
  /**
   * The images and every other image of the series they belong to; `inPlace`: a series'
   * images take the place of its first image, in series order (else they follow at the end).
   */
  stacks: async (imageIds: number[], inPlace = false): Promise<number[]> => {
    const found = await inChunks(
      imageIds,
      (chunk) =>
        request<{ image_ids: number[] }>("/api/catalog/series/stacks", {
          method: "POST",
          body: JSON.stringify({ image_ids: chunk, in_place: inPlace }),
        }),
      (a, b) => ({ image_ids: [...a.image_ids, ...b.image_ids] }),
    );
    return [...new Set(found.image_ids)];
  },
  /** Propose series among the filtered images that are in none (changes nothing). */
  detect: (filters: Filters, options: SeriesDetectOptions) =>
    request<SeriesDetection>("/api/catalog/series/detect", {
      method: "POST",
      body: JSON.stringify({
        filter: { ...filterBody(filters), stack: false, series_id: null },
        camera_gap: options.cameraGap,
        ai_gap: options.aiGap,
        check_ai_gap: options.checkAiGap,
        check_look: options.checkLook,
        max_distance: options.maxDistance,
        min_images: options.minImages,
      }),
    }),
  apply: (proposals: SeriesProposal[]) =>
    request<{ count: number }>("/api/catalog/series/apply", { method: "POST", body: JSON.stringify({ proposals }) }),
};
