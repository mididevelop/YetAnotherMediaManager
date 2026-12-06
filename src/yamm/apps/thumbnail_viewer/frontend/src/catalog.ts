import { hiddenBy } from "@yamm/ui";
import { createContext, useContext } from "react";
import type { CatalogInfo, Feature } from "./types";

/** Response header naming the catalog (database) the server works on. */
const CATALOG_HEADER = "X-YAMM-Catalog";

/** UI state that refers to one catalog's tags and folders: dropped when switching. */
const CATALOG_KEYS = ["yamm.thumbnails.filters", "yamm.thumbnails.recent", "yamm.thumbnails.duplicateScope"];

let expected: string | null = null;
let installed = false;

/**
 * Reload the page as soon as an API response names another catalog than the first one
 * seen: another tab (or `yamm-catalog`) switched the server, and every id on this
 * page belongs to the old catalog.
 */
export function watchCatalog() {
  if (installed) return;
  installed = true;
  const original = window.fetch.bind(window);
  window.fetch = async (...args: Parameters<typeof fetch>) => {
    const response = await original(...args);
    const catalog = response.headers.get(CATALOG_HEADER);
    if (catalog) {
      if (expected === null) expected = catalog;
      else if (catalog !== expected) reloadInto(catalog);
    }
    return response;
  };
}

/** The server works on `database` now: forget the old catalog's filters and reload. */
export function reloadInto(database: string) {
  expected = database;
  try {
    for (const key of CATALOG_KEYS) localStorage.removeItem(key);
  } catch {
    // storage unavailable: nothing to forget
  }
  window.location.reload();
}

/** The catalog in use (`null` while loading). */
export const ActiveCatalog = createContext<CatalogInfo | null>(null);

/** Whether the catalog in use protects its files (no deleting, no XMP export). */
export function useProtectedFiles(): boolean {
  return useContext(ActiveCatalog)?.protect_files ?? false;
}

/**
 * Whether `catalog` offers `feature` (by its type, `specs/katalogtyp.md`); `false` while
 * the catalog is loading.
 */
export function hasFeature(catalog: CatalogInfo | null | undefined, feature: Feature): boolean {
  return catalog?.features.includes(feature) ?? false;
}

/** Whether the catalog in use offers `feature` (by its type). */
export function useFeature(feature: Feature): boolean {
  return hasFeature(useContext(ActiveCatalog), feature);
}

/**
 * Whether the catalog in use lets the folder view split numbered folders: switched on,
 * offered by the catalog type and the files are not protected.
 */
export function useFolderSplit(): boolean {
  const catalog = useContext(ActiveCatalog);
  return (catalog?.folder_split ?? false) && hasFeature(catalog, "folder_split") && !catalog?.protect_files;
}

/** Adds (`on`) or removes a variant folder of the catalog in use (null: catalogs cannot be changed). */
export const SetVariantFolder = createContext<((path: string, on: boolean) => void) | null>(null);

/**
 * The variant folder (spec: varianten) that covers `folder` (itself or an outer one, null:
 * none) and the function that changes the list (null: catalogs cannot be changed here).
 */
export function useVariantFolder(folder: string): { entry: string | null; set: ((path: string, on: boolean) => void) | null } {
  const dirs = useContext(ActiveCatalog)?.variant_dirs;
  return { entry: hiddenBy(folder, dirs), set: useContext(SetVariantFolder) };
}

/** Tooltip for actions blocked by the file protection. */
export const PROTECTED_HINT =
  "Dieser Katalog schützt seine Dateien (Dateischutz): kein Löschen, kein XMP-Export – nur „Entfernen“";
