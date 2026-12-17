import { useCallback, useEffect, useRef, useState } from "react";
import { albumFilters, withValidOrder } from "../albums.ts";
import { filterKey, isUnfiltered, savable } from "../filters";
import { load, loadValue, save } from "../storage";
import { ANY_RATING, DEFAULT_FILTERS, type CatalogImage, type DuplicateFile, type Filters } from "../types";

const FILTERS_KEY = "yamm.thumbnails.filters";
const RECENT_KEY = "yamm.thumbnails.recent";
const RECENT_MAX = 8;
const RECENT_DELAY_MS = 1500;

/**
 * The catalog filter (remembered per browser), the recently used filters and the ways
 * into the catalog that replace the filter. `showCatalog` switches to the catalog view.
 */
export function useCatalogFilters(showCatalog: () => void) {
  const [filters, setFilters] = useState<Filters>(() => withValidOrder(load(FILTERS_KEY, DEFAULT_FILTERS)));
  // the filter before a series was opened, restored by "Zurück"
  const seriesReturn = useRef<Filters | null>(null);
  // the filter before an album was opened, restored by "Zurück"
  const albumReturn = useRef<Filters | null>(null);
  // the filter before a variant group was opened, restored when it is closed
  const variantReturn = useRef<Filters | null>(null);
  // the filter before the similarity view was opened, restored when it is closed
  const similarReturn = useRef<Filters | null>(null);
  const [recent, setRecent] = useState<Partial<Filters>[]>(() => loadValue<Partial<Filters>[]>(RECENT_KEY, []));

  // remember a filter once it has stayed unchanged for a moment (not every keystroke)
  useEffect(() => {
    if (isUnfiltered(filters) || filters.similarTo || filters.contentLike || filters.series || filters.cluster || filters.album || filters.variantGroup || filters.paths.length) return;
    const timer = setTimeout(() => {
      const entry = savable(filters);
      setRecent((current) => {
        const next = [entry, ...current.filter((f) => filterKey(f) !== filterKey(entry))].slice(0, RECENT_MAX);
        save(RECENT_KEY, next);
        return next;
      });
    }, RECENT_DELAY_MS);
    return () => clearTimeout(timer);
  }, [filters]);

  const update = useCallback((patch: Partial<Filters>) => {
    setFilters((current) => {
      const next = withValidOrder({ ...current, ...patch });
      save(FILTERS_KEY, next);
      return next;
    });
  }, []);

  /** Want images with the tag `path` (or no longer); an exclusion of it ends. */
  function toggleTag(path: string) {
    update({
      tags: filters.tags.includes(path) ? filters.tags.filter((t) => t !== path) : [...filters.tags, path],
      excludeTags: filters.excludeTags.filter((t) => t !== path),
      untagged: false,
    });
  }

  /** Leave out images with the tag `path` (or no longer); wanting it ends. */
  function toggleExcludedTag(path: string) {
    update({
      excludeTags: filters.excludeTags.includes(path)
        ? filters.excludeTags.filter((t) => t !== path)
        : [...filters.excludeTags, path],
      tags: filters.tags.filter((t) => t !== path),
      untagged: false,
    });
  }

  /** Show exactly these files in the catalog (a duplicate group), other filters reset. */
  function showFiles(paths: string[]) {
    update({ ...DEFAULT_FILTERS, ...ANY_RATING, order: filters.order, rejected: true, missing: "show", stackSeries: false, paths });
    showCatalog();
  }

  /** Show the images this filter selects (any rating, rejected ones included), other filters reset. */
  function showFilter(patch: Partial<Filters>) {
    update({ ...DEFAULT_FILTERS, ...ANY_RATING, order: filters.order, rejected: true, stackSeries: false, ...patch });
    showCatalog();
  }

  /** Show all images of a series (rejected and missing ones included); "Zurück" restores the filter. */
  function openSeries(series: { id: number; name: string }) {
    if (!filters.series) seriesReturn.current = filters;
    update({ ...DEFAULT_FILTERS, ...ANY_RATING, order: filters.order, rejected: true, missing: "show", series });
    showCatalog();
  }

  /** Show an album in its order (rejected and missing images included); "Zurück" restores the filter. */
  function openAlbum(album: { id: number; name: string }) {
    if (!filters.album) albumReturn.current = filters;
    update(albumFilters(album));
    showCatalog();
  }

  function closeAlbum() {
    const before = albumReturn.current;
    albumReturn.current = null;
    update(before ? { ...before, album: null } : { album: null });
  }

  /** Show all images of a topic (rejected and missing ones included). */
  function openCluster(cluster: { id: number; name: string }) {
    update({ ...DEFAULT_FILTERS, ...ANY_RATING, order: filters.order, rejected: true, missing: "show", stackSeries: false, cluster });
    showCatalog();
  }

  /** Show all images of a variant group (rejected and missing ones included). */
  function openVariantGroup(variantGroup: { id: number; size: number }) {
    if (!filters.variantGroup) variantReturn.current = filters;
    update({ ...DEFAULT_FILTERS, ...ANY_RATING, order: filters.order, rejected: true, missing: "show", stackSeries: false, variantGroup });
    showCatalog();
  }

  /** Leave the variant group: back to the filter it was opened from. */
  function closeVariantGroup() {
    const before = variantReturn.current;
    variantReturn.current = null;
    update(before ? { ...before, variantGroup: null } : { variantGroup: null });
  }

  function closeSeries() {
    const before = seriesReturn.current;
    seriesReturn.current = null;
    update(before ? { ...before, series: null } : { series: null });
  }

  /**
   * Show the images visually similar to `image` (other filters reset, like for prompts);
   * closing the similarity view restores the filter from before.
   */
  const showSimilar = useCallback(
    (image: Pick<CatalogImage, "id" | "filename" | "folder">) => {
      if (!filters.similarTo) similarReturn.current = filters;
      update({
        ...DEFAULT_FILTERS,
        ...ANY_RATING,
        order: filters.order,
        maxDistance: filters.maxDistance,
        similarTo: { id: image.id, name: image.filename, folder: image.folder },
      });
    },
    [update, filters],
  );

  /** End the similarity view: back to the filter it was opened from (the threshold stays). */
  function closeSimilar() {
    const before = similarReturn.current;
    similarReturn.current = null;
    update(before ? { ...before, maxDistance: filters.maxDistance, similarTo: null } : { similarTo: null });
  }

  function showSimilarFile(file: DuplicateFile) {
    showSimilar({ id: file.image_id, filename: file.name, folder: file.path.slice(0, file.path.lastIndexOf("/")) });
    showCatalog();
  }

  /** Rank the filtered images by their content's likeness to `image` (the filters stay). */
  function showSimilarContent(image: CatalogImage) {
    update({ content: "", contentLike: { id: image.id, name: image.filename }, similarTo: null, series: null });
  }

  /**
   * Show the catalog images generated from one prompt text: all other filters are reset
   * (only the sort order stays), rejected and missing images included, so exactly the
   * counted images appear.
   */
  function showPromptImages(hash: string, label: string) {
    update({
      ...DEFAULT_FILTERS,
      ...ANY_RATING,
      order: filters.order,
      rejected: true,
      missing: "show",
      stackSeries: false,
      promptHash: hash,
      promptLabel: label,
    });
    showCatalog();
  }

  return {
    filters,
    update,
    recent,
    toggleTag,
    toggleExcludedTag,
    showFiles,
    showFilter,
    openSeries,
    closeSeries,
    openAlbum,
    closeAlbum,
    openCluster,
    openVariantGroup,
    closeVariantGroup,
    showSimilar,
    showSimilarFile,
    closeSimilar,
    showSimilarContent,
    showPromptImages,
  };
}
