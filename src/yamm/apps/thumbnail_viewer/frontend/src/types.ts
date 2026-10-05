export interface CatalogImage {
  id: number;
  path: string;
  filename: string;
  folder: string;
  width: number | null;
  height: number | null;
  taken_at: string | null;
  rating: number;
  rejected: boolean;
  color_labels: number[];
  tags: string[];
}

export interface ImagePage {
  total: number;
  offset: number;
  images: CatalogImage[];
}

export interface Tag {
  id: number;
  path: string;
  name: string;
  depth: number;
  parent_id: number | null;
  direct: number;
  total: number;
}

export interface CatalogFolder {
  folder: string;
  images: number;
}

export interface CatalogStats {
  images: number;
  tags: number;
  last_synced: string | null;
  darktable_library: string;
}

export interface SyncJob {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  error: string | null;
  created_at: string;
  finished_at: string | null;
  result: Record<string, number> | null;
}

export type SortOrder = "taken_desc" | "taken" | "rating" | "name";

export interface Filters {
  tags: string[];
  match: "all" | "any";
  children: boolean;
  minRating: number;
  rejected: boolean;
  colors: number[];
  folder: string | null;
  order: SortOrder;
}

export const DEFAULT_FILTERS: Filters = {
  tags: [],
  match: "all",
  children: true,
  minRating: 0,
  rejected: false,
  colors: [],
  folder: null,
  order: "taken_desc",
};
