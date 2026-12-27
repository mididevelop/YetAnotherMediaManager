import { useRef, useState } from "react";
import { catalogApi, seriesApi } from "../api";
import { wholeFolder } from "../filters";
import type { CatalogImage, Filters, SemanticPage, SeriesInfo } from "../types";
import type { Busy } from "./useBusy";

/** Images loaded at once. */
export const PAGE_SIZE = 120;

/** Bytes of all files the filter shows; `unsized` of them are not measured yet. */
export interface FilesSize {
  bytes: number;
  unsized: number;
}

interface Options {
  filters: Filters;
  setError: Busy["setError"];
}

/**
 * The catalog images of `filters`, loaded page by page: a filter's pages, the images
 * similar to one (`filters.similarTo`) or a ranking by content (`filters.content`,
 * `filters.contentLike`), with the opened series and how many images of the shown folder
 * the filter hides. A newer load wins over an older one still running.
 */
export function useCatalogPages({ filters, setError }: Options) {
  const [images, setImages] = useState<CatalogImage[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  // `null`: not known (a ranking by likeness or content)
  const [filesSize, setFilesSize] = useState<FilesSize | null>(null);
  // the shown folder without the filter: how many of its images the filter hides
  const [folderAll, setFolderAll] = useState<{ filters: Filters; total: number } | null>(null);
  const [loading, setLoading] = useState(false);
  // source of the similarity view; `indexed` false: no embedding stored yet
  const [similar, setSimilar] = useState<{ source: CatalogImage; indexed: boolean } | null>(null);
  // the search by content shown (`filters.content` or `filters.contentLike`)
  const [content, setContent] = useState<SemanticPage | null>(null);
  // the opened series (`filters.series`) with its size and cover
  const [series, setSeries] = useState<SeriesInfo | null>(null);
  const requestId = useRef(0);

  /** Load the page from `offset` on (0: anew). */
  async function load(offset: number) {
    const id = ++requestId.current;
    setLoading(true);
    setError(null);
    try {
      if (filters.similarTo) {
        const page = await catalogApi.similar(filters.similarTo.id, filters.maxDistance, filters);
        if (id !== requestId.current) return;
        setSimilar({ source: page.source, indexed: page.indexed });
        setContent(null);
        setTotal(page.images.length);
        setFilesSize(null);
        setImages(page.images);
        return;
      }
      if (filters.content.trim() || filters.contentLike) {
        const page = await catalogApi.semantic(filters, offset, PAGE_SIZE);
        if (id !== requestId.current) return;
        setSimilar(null);
        setSeries(null);
        setContent(page);
        setTotal(page.total);
        setFilesSize(null);
        setImages((current) => (offset === 0 ? page.images : [...current, ...page.images]));
        return;
      }
      const all = offset === 0 ? wholeFolder(filters) : null;
      const [page, opened, allPage] = await Promise.all([
        catalogApi.images(filters, offset, PAGE_SIZE),
        filters.series && offset === 0 ? seriesApi.get(filters.series.id).catch(() => null) : Promise.resolve(undefined),
        // only the count matters; a failure just leaves the hint out
        all ? catalogApi.images(all, 0, 1).catch(() => null) : Promise.resolve(null),
      ]);
      if (id !== requestId.current) return; // a newer filter state won the race
      if (offset === 0) setFolderAll(all && allPage?.total != null ? { filters: all, total: allPage.total } : null);
      if (opened !== undefined) setSeries(opened);
      if (!filters.series) setSeries(null);
      setSimilar(null);
      setContent(null);
      if (page.total !== null) setTotal(page.total);
      if (page.total_size !== null) setFilesSize({ bytes: page.total_size, unsized: page.unsized ?? 0 });
      setImages((current) => (offset === 0 ? page.images : [...current, ...page.images]));
    } catch (e) {
      if (id === requestId.current) setError((e as Error).message);
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }

  /** Forget the loaded images (before loading a new filter). */
  function clear() {
    setImages([]);
    setTotal(null);
    setFilesSize(null);
    setFolderAll(null);
  }

  /** Take images that are gone out of the list and the totals. */
  function drop(gone: Set<number>) {
    const bytes = images.reduce((sum, img) => sum + (gone.has(img.id) ? (img.file_size ?? 0) : 0), 0);
    setImages((current) => current.filter((img) => !gone.has(img.id)));
    setTotal((t) => (t === null ? t : t - gone.size));
    setFilesSize((s) => s && { ...s, bytes: Math.max(0, s.bytes - bytes) });
  }

  return { images, setImages, total, filesSize, drop, folderAll, loading, similar, content, series, load, clear };
}
