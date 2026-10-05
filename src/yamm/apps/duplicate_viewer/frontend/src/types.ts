export interface FileInfo {
  path: string;
  name: string;
  size: number;
  width: number | null;
  height: number | null;
  modified: string;
}

export interface ScanResult {
  folder: string;
  image_count: number;
  groups: FileInfo[][];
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
