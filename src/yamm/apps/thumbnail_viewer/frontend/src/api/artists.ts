/** The artist overview (the tab "Artists"). */

import { request } from "@yamm/ui";
import type { Artist, ArtistPatch, Artists } from "../types";

export const artistsApi = {
  list: () => request<Artists>("/api/artists"),
  change: (tagId: number, patch: ArtistPatch) =>
    request<Artist>(`/api/artists/${tagId}`, { method: "PATCH", body: JSON.stringify(patch) }),
  /** Images a cover can be chosen from (ids, best rated and newest first). */
  covers: (tagId: number, limit = 60) => request<number[]>(`/api/artists/${tagId}/covers?limit=${limit}`),
};
