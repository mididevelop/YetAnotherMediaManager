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

/** The most important EXIF data of an image (`exposure_time` in s, `focal_length` in mm). */
export interface ExifInfo {
  taken_at: string | null;
  camera_maker: string | null;
  camera_model: string | null;
  lens: string | null;
  exposure_time: number | null;
  aperture: number | null;
  iso: number | null;
  focal_length: number | null;
}
