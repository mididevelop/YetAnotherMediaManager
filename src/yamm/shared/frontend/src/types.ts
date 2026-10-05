export interface FileInfo {
  path: string;
  name: string;
  size: number;
  width: number | null;
  height: number | null;
  modified: string;
}

export interface DirEntry {
  path: string;
  name: string;
  image_count: number;
  has_children: boolean;
}
