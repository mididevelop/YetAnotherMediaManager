/** Duplicates, similar images, search by content and tag suggestions. */

import { request } from "@yamm/ui";
import type {
  DuplicateJob,
  DuplicateScope,
  DuplicateStats,
  Filters,
  ImageTagSuggestions,
  ScanMatch,
  SearchStats,
  SeriesOutliers,
  TagSuggestions,
  CoverageReport,
  PromptCoverage,
  PromptFit,
  PromptVariants,
  Taste,
  Topic,
  Topics,
} from "../types";
import { filterBody } from "./body.ts";

export const duplicatesApi = {
  stats: () => request<DuplicateStats>("/api/duplicates/stats"),
  /** Analyse the catalog images without a stored analysis (in the background). */
  analyse: () => request<DuplicateJob>("/api/duplicates/analyse", { method: "POST" }),
  jobs: () => request<DuplicateJob[]>("/api/duplicates/jobs"),
  job: (id: string) => request<DuplicateJob>(`/api/duplicates/jobs/${id}`),
  cancel: (id: string) => request<DuplicateJob>(`/api/duplicates/jobs/${id}/cancel`, { method: "POST" }),
  scan: (scope: DuplicateScope, minSimilarity: number, match: ScanMatch = "content") =>
    request<DuplicateJob>("/api/duplicates/scan", {
      method: "POST",
      body: JSON.stringify({
        filter: { ...filterBody(scope.filters), folder: null, folders: scope.folders, recursive: scope.recursive },
        min_similarity: minSimilarity,
        match,
      }),
    }),
  /** Make the images one variant group: the scan no longer pairs them with each other. */
  markVariants: (imageIds: number[]) =>
    request<{ group_id: number; images: number }>("/api/duplicates/variants", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
  /** Take the images out of their variant groups. */
  unmarkVariants: (imageIds: number[]) =>
    request<{ removed: number }>("/api/duplicates/variants/remove", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
};

export const searchApi = {
  stats: () => request<SearchStats>("/api/search/stats"),
  /** Analyse the catalog images not yet known to the search by content (in the background). */
  analyse: () => request<DuplicateJob>("/api/search/analyse", { method: "POST" }),
  jobs: () => request<DuplicateJob[]>("/api/search/jobs"),
  job: (id: string) => request<DuplicateJob>(`/api/search/jobs/${id}`),
  cancel: (id: string) => request<DuplicateJob>(`/api/search/jobs/${id}/cancel`, { method: "POST" }),
  /** Images of a series that look unlike the rest of it (analysed images only). */
  seriesOutliers: (seriesId: number) => request<SeriesOutliers>(`/api/search/series/${seriesId}/outliers`),
  /** The topics (clusters of images with alike content), biggest first. */
  topics: () => request<Topics>("/api/search/clusters"),
  /** Cluster the analysed images `filters` selects (`count`: topics to look for, default by size). */
  rebuildTopics: (count: number | null, filters: Filters) =>
    request<Topics>("/api/search/clusters", { method: "POST", body: JSON.stringify({ count, filter: filterBody(filters) }) }),
  /** Rename a topic (blank: named from the tags of its images again). */
  renameTopic: (id: number, name: string) =>
    request<Topic>(`/api/search/clusters/${id}`, { method: "PATCH", body: JSON.stringify({ name }) }),
  /** Name every topic with suggested names after its best one. */
  adoptTopicNames: () => request<Topics>("/api/search/clusters/adopt-suggestions", { method: "POST" }),
  /** Discard the suggested names of a topic. */
  discardTopicNames: (id: number) => request<void>(`/api/search/clusters/${id}/suggestions`, { method: "DELETE" }),
  /** Give all images of a topic a tag (created if needed). */
  tagTopic: (id: number, path: string) =>
    request<{ path: string; added: number }>(`/api/search/clusters/${id}/tag`, {
      method: "POST",
      body: JSON.stringify({ path }),
    }),
  /** Learn the taste profile from ratings and rejects; probable rejects and favourites. */
  taste: () => request<Taste>("/api/search/taste"),
  /** Images fitting their prompt clearly worse than usual. */
  promptFit: () => request<PromptFit>("/api/search/prompt-fit"),
  /** Which phrases make a visible difference, how the variants fare (whole catalog). */
  coverageReport: () => request<CoverageReport>("/api/search/prompt-coverage"),
  /** Which alternative of each `{a|b}` group the images of a prompt text show. */
  promptVariants: (hash: string) =>
    request<PromptVariants>(`/api/search/prompt-variants?hash=${encodeURIComponent(hash)}`),
  /** Which parts of its prompt an image shows. */
  promptCoverage: (imageId: number) => request<PromptCoverage>(`/api/search/prompt-coverage/${imageId}`),
  /** Tags worth adding to these images: from similar tagged images and the content. */
  tagSuggestions: (imageIds: number[]) =>
    request<TagSuggestions>("/api/search/tag-suggestions", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
  /** Tags worth adding to each image on its own (at most `PER_IMAGE_CHUNK` images). */
  tagSuggestionsPerImage: (imageIds: number[]) =>
    request<ImageTagSuggestions>("/api/search/tag-suggestions/per-image", {
      method: "POST",
      body: JSON.stringify({ image_ids: imageIds }),
    }),
};

/** Images per request of the tag suggestions per image (the server takes at most 200). */
export const PER_IMAGE_CHUNK = 200;
