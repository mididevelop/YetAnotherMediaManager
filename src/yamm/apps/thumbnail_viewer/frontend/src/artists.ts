/** Pure helpers of the tab "Artists" (spec: artists). */

import { compareSortable, letterOf, searchKey, sortable } from "./letters.ts";
import type { Artist } from "./types/index.ts";

export { LETTERS, letterOf, searchKey } from "./letters.ts";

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

/** The top-level tag the artists are below. */
const ARTIST_ROOT = "artist";

/** Whether `path` names a tag right below the top-level `artist` (`artist|Ann`). */
export function isArtistPath(path: string): boolean {
  const [root, name, ...rest] = path.split("|");
  return root.toLowerCase() === ARTIST_ROOT && (name ?? "").trim() !== "" && rest.length === 0;
}

/** Whether the label or a spelling contains the text (spaces and signs left out). */
export function matchesArtist(artist: Artist, text: string): boolean {
  const needle = searchKey(text);
  return !needle || [artist.label, ...artist.spellings].some((w) => searchKey(w).includes(needle));
}

const byName = (a: Artist, b: Artist) =>
  compareSortable(sortable(a.label), sortable(b.label));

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

/** A proposal of the artist field: the artist and the spelling that matched (if not the name). */
export interface ArtistSuggestion {
  artist: Artist;
  spelling: string | null;
}

/** most proposals the artist field lists */
export const SUGGESTION_LIMIT = 8;

/**
 * Proposals of the filter bar's artist field (spec: artist-filter): names starting with the
 * text (also after "the "), then names containing it, then spellings containing it; more
 * images first, then by name. Artists in `chosen` (tag paths) are left out.
 */
export function suggestArtists(
  artists: readonly Artist[],
  text: string,
  chosen: readonly string[] = [],
  limit = SUGGESTION_LIMIT,
): ArtistSuggestion[] {
  const needle = searchKey(text);
  if (!needle) return [];
  const taken = new Set(chosen.map((p) => p.toLowerCase()));
  const ranked: { rank: number; suggestion: ArtistSuggestion }[] = [];
  for (const artist of artists) {
    if (taken.has(artist.tag_path.toLowerCase())) continue;
    const name = searchKey(artist.label);
    if (name.startsWith(needle) || searchKey(sortable(artist.label)).startsWith(needle)) {
      ranked.push({ rank: 0, suggestion: { artist, spelling: null } });
    } else if (name.includes(needle)) {
      ranked.push({ rank: 1, suggestion: { artist, spelling: null } });
    } else {
      const spelling = artist.spellings.find((w) => searchKey(w).includes(needle));
      if (spelling !== undefined) ranked.push({ rank: 2, suggestion: { artist, spelling } });
    }
  }
  return ranked
    .sort(
      (a, b) =>
        a.rank - b.rank || b.suggestion.artist.images - a.suggestion.artist.images || byName(a.suggestion.artist, b.suggestion.artist),
    )
    .slice(0, limit)
    .map((r) => r.suggestion);
}

/** Up to two initials of a name, for a card or proposal without cover. */
export const initials = (label: string) =>
  label
    .split(/[\s_-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w.charAt(0).toUpperCase())
    .join("");
