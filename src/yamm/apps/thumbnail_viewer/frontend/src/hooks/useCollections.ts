import { useCallback, useEffect, useState } from "react";
import { collectionsApi } from "../api";
import type { Collection } from "../types";

export interface Collections {
  /** Saved filters and albums by name (`null`: not loaded yet). */
  list: Collection[] | null;
  error: string | null;
  /** Fetch them anew (an album got or lost images, a name changed). */
  reload: () => void;
}

/** The catalog's collections, shared by the sidebar and the catalog view. */
export function useCollections(): Collections {
  const [list, setList] = useState<Collection[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(() => {
    collectionsApi
      .list()
      .then((collections) => {
        setList(collections);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, []);
  useEffect(reload, [reload]);

  return { list, error, reload };
}
