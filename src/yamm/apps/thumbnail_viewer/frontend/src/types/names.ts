/** Names in file and folder names and the tags they give (`specs/namen.md`). */

export type NameKind = "artist" | "series" | "character" | "other";
export type NameState = "proposed" | "approved" | "ignored";
/** What the folders of a level are named after (`""`: nothing). */
/** "known": a series or a character, whichever is known by the folder's name */
export type NameLevel = "" | "artist" | "series" | "character" | "known";

export interface NameRule {
  dir: string;
  levels: NameLevel[];
  /** some folders below `dir` (relative) */
  examples: string[];
}

export interface CatalogName {
  id: number;
  kind: NameKind;
  label: string;
  spellings: string[];
  /** the series of a character */
  series_id: number | null;
  state: NameState;
  /** counts outside its own folder too, without its series next to it */
  anywhere: boolean;
  /** the tag it gives or would get */
  tag: string;
  tag_exists: boolean;
  /** `tag` is an existing tag that only looks similar */
  similar: boolean;
  /** top-level tag an approval merges into `tag` */
  takes_over: string | null;
  images: number;
  /** those of `images` outside its own folder */
  elsewhere: number;
  /** images where it occurs but does not count */
  unsure: number;
}

export interface CatalogNames {
  rules: NameRule[];
  suggested_rules: NameRule[];
  names: CatalogName[];
}

export interface NamePatch {
  kind?: NameKind;
  label?: string;
  spellings?: string[];
  series_id?: number;
  /** blank: the usual tag */
  tag?: string;
  anywhere?: boolean;
}

export interface NameExample {
  image_id: number;
  path: string;
  how: "folder" | "named" | "unsure";
}
