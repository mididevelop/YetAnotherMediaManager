import { useState } from "react";
import { restore, savable } from "../filters";
import { loadValue, save } from "../storage";
import { ANY_RATING, DEFAULT_FILTERS, type DuplicateScope, type Filters } from "../types";

const SCOPE_KEY = "yamm.thumbnails.duplicateScope";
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

  return { scope, change, fromFilter };
}
