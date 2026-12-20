import { useState } from "react";
import { restore, savable } from "../filters";
import { loadValue, save } from "../storage";
import { ANY_RATING, DEFAULT_FILTERS, type DuplicateScope, type Filters } from "../types";

const SCOPE_KEY = "yamm.thumbnails.duplicateScope";
/** The catalog filter the scope was last taken from (see `takeCatalog`). */
const TAKEN_KEY = "yamm.thumbnails.duplicateScopeTaken";
export const DEFAULT_SCOPE: DuplicateScope = { filters: { ...DEFAULT_FILTERS, ...ANY_RATING }, folders: [], recursive: true };

/** The stored duplicate scope; older versions stored one folder (in the filter or alone) and tags. */
function loadScope(): DuplicateScope {
  const stored = loadValue<Record<string, unknown> | null>(SCOPE_KEY, null);
  if (!stored) return DEFAULT_SCOPE;
  const recursive = stored.recursive !== false;
  if (stored.filters) {
    const filters = restore(stored.filters as Partial<Filters>);
    const folders = Array.isArray(stored.folders) ? (stored.folders as string[]) : filters.folder ? [filters.folder] : [];
    return { filters: { ...filters, folder: null }, folders, recursive };
  }
  return {
    filters: restore({ tags: (stored.tags as string[]) ?? [], match: stored.match_all === false ? "any" : "all" }),
    folders: stored.folder ? [stored.folder as string] : [],
    recursive,
  };
}

/** What the catalog has chosen: its folder, series, album, artists and works. */
const catalogChoice = ({ folder, series, album, artists, works }: Filters): Partial<Filters> => ({
  ...(folder ? { folder } : {}),
  ...(series ? { series } : {}),
  ...(album ? { album } : {}),
  ...(artists.length ? { artists } : {}),
  ...(works.length ? { works } : {}),
});

/** What the duplicate scan compares (remembered per browser). */
export function useDuplicateScope() {
  const [scope, setScope] = useState<DuplicateScope>(loadScope);

  function change(next: DuplicateScope) {
    setScope(next);
    save(SCOPE_KEY, { ...next, filters: savable(next.filters) });
  }

  /** Scan the images of a catalog filter; its folder becomes the chosen folder. */
  function fromFilter(patch: Partial<Filters>) {
    // the scan compares images; a search by content only ranks them
    const { folder, ...rest } = patch;
    const filters = { ...DEFAULT_FILTERS, ...ANY_RATING, ...rest, similarTo: null, content: "", contentLike: null };
    change({ filters, folders: folder ? [folder] : [], recursive: scope.recursive });
  }

  /**
   * Entering the duplicates from another view: a folder, series, album, artist or work chosen
   * in the catalog becomes the scope, once that choice changed since it was last taken (the
   * rest of the catalog filter, e.g. its stars, stays out). Without a choice, or with the same
   * one, the scope set in the duplicates stays.
   */
  function takeCatalog(filters: Filters) {
    const choice = catalogChoice(filters);
    const key = JSON.stringify({ ...choice, series: choice.series?.id, album: choice.album?.id });
    if (key === loadValue<string | null>(TAKEN_KEY, null)) return;
    save(TAKEN_KEY, key);
    if (Object.keys(choice).length) fromFilter(choice);
  }

  return { scope, change, fromFilter, takeCatalog };
}
