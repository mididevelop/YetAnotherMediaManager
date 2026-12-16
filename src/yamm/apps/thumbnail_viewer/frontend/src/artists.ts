/** Pure helpers of the tab "Artists" (spec: artists). */

import type { Artist } from "./types/index.ts";

export type ArtistSort = "name" | "images" | "imported" | "rating";
/** narrow the list: artists with unrated images, or without a cover chosen by hand */
export type ArtistOnly = "" | "unrated" | "uncovered";

export interface ArtistQuery {
  text: string;
  sort: ArtistSort;
  descending: boolean;
  only: ArtistOnly;
}

export const SORT_LABELS: Record<ArtistSort, string> = {
  name: "Name",
  images: "Bilder",
  imported: "Zuletzt importiert",
  rating: "Bewertung",
};

export const ONLY_LABELS: Record<ArtistOnly, string> = {
  "": "Alle",
  unrated: "mit unbewerteten Bildern",
  uncovered: "ohne gewähltes Titelbild",
};

/** the bar's groups: digits and other signs, then A to Z */
export const LETTERS = ["#", ..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"];

/** The top-level tag the artists are below. */
const ARTIST_ROOT = "artist";

const bare = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** `text` without a leading "the " (sorting and letters go by the rest). */
const sortable = (label: string) => bare(label.trim()).replace(/^the\s+/, "");

/** `text` lower case, without accents, spaces and signs: "Studio Kuma" → "studiokuma". */
export const searchKey = (text: string) => bare(text).replace(/[^\p{L}\p{N}]/gu, "");

/** The group of an artist in the letter bar: A–Z by the first letter (without "the "), else "#". */
export function letterOf(label: string): string {
  const first = sortable(label).charAt(0).toUpperCase();
  return first >= "A" && first <= "Z" ? first : "#";
}

/** Whether the label or a spelling contains the text (spaces and signs left out). */
export function matchesArtist(artist: Artist, text: string): boolean {
  const needle = searchKey(text);
  return !needle || [artist.label, ...artist.spellings].some((w) => searchKey(w).includes(needle));
}

const byName = (a: Artist, b: Artist) =>
  sortable(a.label).localeCompare(sortable(b.label), "de", { sensitivity: "base", numeric: true });

/** The value an order compares (`null`: always last). */
function valueOf(artist: Artist, sort: ArtistSort): number | null {
  switch (sort) {
    case "images":
      return artist.images;
    case "imported":
      return artist.last_imported === null ? null : Date.parse(artist.last_imported);
    case "rating":
      return artist.avg_rating;
    case "name":
      return 0;
  }
}

/** The artists the query selects, in its order; ties and the name order go by name. */
export function selectArtists(artists: readonly Artist[], query: ArtistQuery): Artist[] {
  const shown = artists.filter(
    (a) =>
      matchesArtist(a, query.text) &&
      (query.only !== "unrated" || a.images > a.rated) &&
      (query.only !== "uncovered" || !a.cover_chosen),
  );
  const sign = query.descending ? -1 : 1;
  return shown.sort((a, b) => {
    if (query.sort === "name") return sign * byName(a, b);
    const [x, y] = [valueOf(a, query.sort), valueOf(b, query.sort)];
    if (x === null || y === null) return x === y ? byName(a, b) : x === null ? 1 : -1;
    return sign * (x - y) || byName(a, b);
  });
}

/** Artists in the order given, cut into runs of one letter (for the name order). */
export function groupByLetter(artists: readonly Artist[]): [string, Artist[]][] {
  const groups: [string, Artist[]][] = [];
  for (const artist of artists) {
    const letter = letterOf(artist.label);
    const last = groups.at(-1);
    if (last && last[0] === letter) last[1].push(artist);
    else groups.push([letter, [artist]]);
  }
  return groups;
}

/** The pinned artists by name. */
export const pinnedArtists = (artists: readonly Artist[]) =>
  artists.filter((a) => a.pinned_at !== null).sort(byName);

/** The artist tags (`artist|<name>`) among an image's tags, each once; sub-tags count for their artist. */
export function artistTagsOf(paths: readonly string[]): string[] {
  const found = new Set<string>();
  for (const path of paths) {
    const [top, name] = path.split("|");
    if (name && top.toLowerCase() === ARTIST_ROOT) found.add(`${top}|${name}`);
  }
  return [...found];
}
