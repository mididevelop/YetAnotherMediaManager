/** Series of images and their detection. */

export type SeriesKind = "camera" | "ai_batch" | "ai_variation" | "similar" | "manual" | "darktable";

/** A series of nearly equal images, shown as one stack with its cover. */
export interface SeriesInfo {
  id: number;
  name: string;
  kind: SeriesKind;
  size: number;
  cover_id: number | null;
  /** Place of the image in the series (0 = first). */
  position?: number | null;
}

/** A series of the overview with its time span. */
export interface SeriesSummary {
  id: number;
  name: string;
  kind: SeriesKind;
  size: number;
  cover_id: number | null;
  first_taken: string | null;
  last_taken: string | null;
  /** Number of different folders its images lie in. */
  folders: number;
  issues: SeriesIssue[];
}

/** Peculiarities of a series: only two images, several folders, no valid cover, gaps in the order. */
export type SeriesIssue = "pair" | "folders" | "cover" | "gaps";

export type SeriesIssueCounts = Record<SeriesIssue, number>;

export interface SeriesPage {
  total: number;
  items: SeriesSummary[];
}

export type SeriesSort = "name" | "size" | "date" | "created";

/** Search, sort and kind filter of the series overview. */
export interface SeriesQuery {
  q: string;
  kind: SeriesKind | "";
  /** only series with this peculiarity ("any": with at least one) */
  issue: SeriesIssue | "any" | "";
  sort: SeriesSort;
  descending: boolean;
}

export const DEFAULT_SERIES_QUERY: SeriesQuery = { q: "", kind: "", issue: "", sort: "date", descending: true };

/** A series proposed by the detection, images in series order. */
export interface SeriesProposal {
  kind: SeriesKind;
  name: string;
  image_ids: number[];
  cover_id: number;
}

export interface SeriesDetection {
  /** images looked at (those of the filter in no series) */
  images: number;
  /** all proposals found (`proposals` lists at most 2000) */
  total: number;
  proposals: SeriesProposal[];
}

/** Limits of the series detection. */
export interface SeriesDetectOptions {
  /** most seconds between two shots of a burst */
  cameraGap: number;
  /** most seconds between two generated images */
  aiGap: number;
  /** limit AI series by `aiGap` (off: any time apart) */
  checkAiGap: boolean;
  /** split where the picture changes (stored analyses) */
  checkLook: boolean;
  /** most cosine distance between neighbours */
  maxDistance: number;
  /** fewest images of a proposed series (at least 2) */
  minImages: number;
}
