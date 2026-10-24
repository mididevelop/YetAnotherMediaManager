import { useEffect, useState } from "react";
import { catalogsApi, versionApi } from "../api";
import type { CatalogsState } from "../types";

/** The YAMM version of the server (null if unknown). */
export function useVersion() {
  const [version, setVersion] = useState<string | null>(null);
  useEffect(() => {
    versionApi
      .get()
      .then((v) => setVersion(v.version))
      .catch(() => setVersion(null));
  }, []);
  return version;
}

/**
 * The catalog in use; checked again when the tab gets the focus back, so a switch in
 * another tab is noticed (the response header makes the page reload).
 */
export function useCatalogs() {
  const [catalogs, setCatalogs] = useState<CatalogsState | null>(null);
  useEffect(() => {
    const refresh = () => {
      catalogsApi
        .state()
        .then(setCatalogs)
        .catch(() => setCatalogs(null));
    };
    refresh();
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);
  return [catalogs, setCatalogs] as const;
}
