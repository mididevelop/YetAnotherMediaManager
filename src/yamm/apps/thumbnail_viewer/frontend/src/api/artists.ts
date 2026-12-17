/** The artist overview (the tab "Artists"). */

import { request } from "@yamm/ui";
import type { Artist, ArtistPatch, Artists, Work } from "../types";

export const artistsApi = {
  list: () => request<Artists>("/api/artists"),
  /** The works (series names) and the characters without one. */
  works: () => request<Artists>("/api/artists/works"),
  work: (tagId: number) => request<Work>(`/api/artists/works/${tagId}`),
  /** Every character (search of the works, the filter's name field). */
  characters: () => request<Artists>("/api/artists/characters"),
  change: (tagId: number, patch: ArtistPatch) =>
    request<Artist>(`/api/artists/${tagId}`, { method: "PATCH", body: JSON.stringify(patch) }),
  /** Images a cover can be chosen from (ids, best rated and newest first). */
  covers: (tagId: number, limit = 60) => request<number[]>(`/api/artists/${tagId}/covers?limit=${limit}`),
};
