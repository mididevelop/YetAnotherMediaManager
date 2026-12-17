/** The overviews of artists, works and characters (tabs "Artists" and "Figuren", specs: artists, serien-figuren). */

/** What a card stands for: an artist, a work (series name) or a character. */
export type CardKind = "artist" | "series" | "character";

/** One card: an artist, work or character tag with its figures and cover. */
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
  /** the card's folder by the name rules */
  folder: string | null;
  kind: CardKind;
  /** characters of a work */
  characters: number;
  /** the work of a character */
  work: string | null;
}

export interface Artists {
  artists: Artist[];
  /** names of this kind waiting for approval in the tab "Namen" */
  proposed: number;
  /** works only: characters whose parent tag is no work ("Ohne Werk") */
  loose?: Artist[];
}

/** A work and its characters. */
export interface Work {
  work: Artist;
  characters: Artist[];
}

/** A new cover (`null`: back to the one by default) and/or pinning; left out: unchanged. */
export interface ArtistPatch {
  cover_id?: number | null;
  pinned?: boolean;
}
