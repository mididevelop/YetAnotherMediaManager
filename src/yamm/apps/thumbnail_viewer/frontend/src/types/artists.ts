/** The artist overview (the tab "Artists", spec: artists). */

/** One card: an artist tag right below `artist` with its figures and cover. */
export interface Artist {
  tag_id: number;
  tag_path: string;
  label: string;
  /** other spellings of the names on the tag */
  spellings: string[];
  /** a name of the list (tab "Namen") gives the tag */
  named: boolean;
  /** images and videos that are not rejected, with sub-tags, each once */
  images: number;
  videos: number;
  /** rated (at least one star) and not rejected */
  rated: number;
  rejected: number;
  avg_rating: number | null;
  last_imported: string | null;
  /** chosen by hand or the best rated image (`null`: no image) */
  cover_id: number | null;
  cover_chosen: boolean;
  pinned_at: string | null;
  /** the artist's folder by the name rules */
  folder: string | null;
}

export interface Artists {
  artists: Artist[];
  /** artist names waiting for approval in the tab "Namen" */
  proposed: number;
}

/** A new cover (`null`: back to the one by default) and/or pinning; left out: unchanged. */
export interface ArtistPatch {
  cover_id?: number | null;
  pinned?: boolean;
}
