import type { FileInfo } from "@yamm/ui";

export type { FileInfo };

export interface ScanResult {
  /** Description of the scanned source (folder or catalog selection). */
  folder: string;
  image_count: number;
  groups: FileInfo[][];
  /** Newly computed embeddings (catalog scans reuse stored ones). */
  encoded: number | null;
}

export interface CatalogScope {
  folder: string | null;
  tags: string[];
  match_all: boolean;
}

export interface CatalogFolder {
  folder: string;
  images: number;
}

export interface CatalogTag {
  path: string;
  name: string;
  depth: number;
  total: number;
}

export type JobStatus = "queued" | "running" | "done" | "failed";

export interface Job {
  id: string;
  kind: string;
  status: JobStatus;
  params: Record<string, unknown>;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  result: ScanResult | null;
}

export interface Match {
  file: FileInfo;
  distance: number;
}

export interface Stats {
  embeddings: number;
  roots: string[];
}

export interface TrashResult {
  moved: Record<string, string>;
  failed: Record<string, string>;
}

/** Another YAMM app: explicit `url` or `port` on the current host. */
export interface AppLink {
  port: number;
  url: string | null;
}
