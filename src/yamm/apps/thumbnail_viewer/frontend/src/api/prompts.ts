/** Prompts and captions. */

import { request } from "@yamm/ui";
import type {
  CaptionJob,
  CaptionOptions,
  CaptionStatus,
  ConversionJob,
  FamilyPage,
  OrphanTrashResult,
  GeneratorStats,
  PromptDetail,
  PromptPhrases,
  PromptPage,
  PromptQuery,
  PromptStats,
  PromptSuggestion,
  PromptTarget,
  UnlinkedPage,
} from "../types";

export const promptApi = {
  list: (query: PromptQuery, offset: number, limit: number) => {
    const params = new URLSearchParams({ order: query.order, offset: String(offset), limit: String(limit) });
    if (query.q.trim()) params.set("q", query.q.trim());
    if (query.favorites) params.set("favorites", "true");
    if (query.linkedOnly) params.set("linked", "true");
    return request<PromptPage>(`/api/prompts?${params}`);
  },
  get: (id: number) => request<PromptDetail>(`/api/prompts/${id}`),
  /** Prompt texts differing in a few places, grouped (the most images first). */
  families: (offset: number, limit: number) =>
    request<FamilyPage>(`/api/prompts/families?offset=${offset}&limit=${limit}`),
  /** The files of the present images of these prompt texts (at most 5000). */
  files: (hashes: string[]) =>
    request<{ paths: string[] }>("/api/prompts/files", { method: "POST", body: JSON.stringify({ hashes }) }),
  stats: () => request<PromptStats>("/api/prompts/stats"),
  /** Per model, sampler, steps and CFG: images, ratings, rejects. */
  generators: () => request<GeneratorStats>("/api/prompts/generators"),
  /** Prompt phrases leaning to good or to rejected images. */
  phrases: () => request<PromptPhrases>("/api/prompts/phrases"),
  unlinked: (offset: number, limit: number) =>
    request<UnlinkedPage>(`/api/prompts/unlinked?offset=${offset}&limit=${limit}`),
  /** Move the sidecars without any image into the trash (`dryRun`: only count them). */
  trashOrphans: (ids: number[] | null, dryRun = false) =>
    request<OrphanTrashResult>("/api/prompts/unlinked/trash", {
      method: "POST",
      body: JSON.stringify({ ids, dry_run: dryRun }),
    }),
  /** Converted prompts (SDXL, Midjourney, Flux) saved beside an image. */
  suggestions: (imageId: number) =>
    request<PromptSuggestion[]>(`/api/prompts/suggestions?image_id=${imageId}`),
  discardSuggestion: (id: number) => request<void>(`/api/prompts/suggestions/${id}`, { method: "DELETE" }),
  favorite: (hash: string, favorite: boolean) =>
    request<{ effective_hash: string; favorite: boolean }>(`/api/prompts/favorites/${hash}`, {
      method: favorite ? "PUT" : "DELETE",
    }),
};

export const captionApi = {
  status: () => request<CaptionStatus>("/api/captions/status"),
  /** Write titles and/or descriptions of catalog images in the background. */
  start: (imageIds: number[], options: CaptionOptions) =>
    request<CaptionJob>("/api/captions/jobs", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, ...options }),
    }),
  /** Let the model choose tags from the catalog's tags; shown among the tag suggestions. */
  proposeTags: (imageIds: number[], overwrite: boolean) =>
    request<CaptionJob>("/api/captions/tags", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds, overwrite }),
    }),
  /** Let the model suggest names for topics (`null`: all "Thema N" without suggestions). */
  nameTopics: (ids: number[] | null) =>
    request<CaptionJob>("/api/captions/topics", { method: "POST", body: JSON.stringify({ cluster_ids: ids }) }),
  topicJobs: () => request<CaptionJob[]>("/api/captions/topics"),
  /** Convert the prompt of an image for other generators; saved as proposals. */
  convertPrompt: (imageId: number, targets: PromptTarget[]) =>
    request<ConversionJob>("/api/captions/prompts", {
      method: "POST",
      body: JSON.stringify({ image_id: imageId, targets }),
    }),
  conversion: (id: string) => request<ConversionJob>(`/api/captions/prompts/${id}`),
  jobs: () => request<CaptionJob[]>("/api/captions/jobs"),
  job: (id: string) => request<CaptionJob>(`/api/captions/jobs/${id}`),
  cancel: (id: string) => request<CaptionJob>(`/api/captions/jobs/${id}/cancel`, { method: "POST" }),
};
