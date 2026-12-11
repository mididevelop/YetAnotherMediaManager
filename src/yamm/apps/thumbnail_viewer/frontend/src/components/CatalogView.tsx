import { Lightbox, type LightboxItem } from "@yamm/ui";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { catalogApi, duplicatesApi, gifJoinApi, seriesApi } from "../api";
import { gridColumns } from "../grid";
import { useBusy } from "../hooks/useBusy";
import { useCaptioner } from "../hooks/useCaptioner";
import { useGridKeys } from "../hooks/useGridKeys";
import { useMetadataClipboard } from "../hooks/useMetadataClipboard";
import { useRemovalActions } from "../hooks/useRemovalActions";
import { useSeriesActions } from "../hooks/useSeriesActions";
import { useStableActions } from "../hooks/useStableActions";
import type { UndoResult } from "../types";
import { UNDOABLE_EVENT, UNDONE_EVENT } from "../undo";
import { describeUndo, undoGroup, undoLastOwn } from "../undoActions";
import { wholeFolder } from "../filters";
import { editForKey, isTyping } from "../keys";
import type {
  CaptionJob,
  CatalogImage,
  Filters,
  ImageEdit,
  SemanticPage,
  MetadataClipboard,
  SeriesInfo,
  Tag,
  TaggingResult,
  UpscaleJob,
  UpscaleOptions,
} from "../types";
import { catalogLightboxItem } from "./catalogLightbox";
import { describeCopied } from "./CopyPasteControls";
import { FolderActions } from "./FolderActions";
import { ImageInfoPanel } from "./ImageInfoPanel";
import { SelectionBar } from "./SelectionBar";
import { LoadMore } from "./LoadMore";
import { SimilarBanner } from "./SimilarBanner";
import { ContentBanner } from "./ContentBanner";
import { GridTile, type TileActions } from "./GridTile";
import { SeriesBanner } from "./SeriesBanner";
import { CaptionBanner } from "./CaptionBanner";
import { lazyNamed } from "../lazyNamed";
import { useFeature } from "../catalog";
import { useImageVideoAvailable } from "../imagevideo/useImageVideo";
import { joinablePair } from "../pairs";
import { inGridOrder } from "../slideshow/playlist.ts";
import { filterSource, useSlideshow } from "../slideshow/useSlideshow";

// loaded on first use (keeps the main bundle small)
const CompareView = lazyNamed(() => import("./CompareView"), "CompareView");
const MetadataDialog = lazyNamed(() => import("./MetadataDialog"), "MetadataDialog");
const TagReviewDialog = lazyNamed(() => import("./TagReviewDialog"), "TagReviewDialog");
const CaptionDialog = lazyNamed(() => import("./CaptionDialog"), "CaptionDialog");
const GifJoinDialog = lazyNamed(() => import("./GifJoinDialog"), "GifJoinDialog");
const ImageVideoDialog = lazyNamed(() => import("./ImageVideoDialog"), "ImageVideoDialog");
const ConvertDialog = lazyNamed(() => import("./ConvertDialog"), "ConvertDialog");

const PAGE_SIZE = 120;

/** Short German text of an edit, for the notice after editing several images. */
function describeEdit(change: ImageEdit): string {
  const parts: string[] = [];
  if (change.rating !== undefined) parts.push(change.rating ? `Bewertung ${"★".repeat(change.rating)}` : "Bewertung entfernt");
  if (change.rejected !== undefined) parts.push(change.rejected ? "Abgelehnt" : "Ablehnung aufgehoben");
  if (change.add_labels?.length || change.remove_labels?.length) parts.push("Farbmarken geändert");
  if (parts.length === 0) parts.push("Metadaten geändert");
  return parts.join(", ");
}

interface Props {
  filters: Filters;
  tileSize: number;
  /** Changes after a sync to force a reload. */
  reloadKey: number;
  tags: Tag[];
  onTag: (path: string, exclude: boolean) => void;
  onTagsChanged: (tags: Tag[]) => void;
  upscaleOptions: UpscaleOptions | null;
  onUpscaleStarted: (job: UpscaleJob) => void;
  /** Changes when upscaled images were finished: refresh the marks of loaded images. */
  upscaleDoneKey: number;
  /** Show all catalog images of one prompt text (from the lightbox). */
  onShowPromptImages: (hash: string, label: string) => void;
  /** Show the images visually similar to `image`. */
  onSimilar: (image: CatalogImage) => void;
  /** Rank the filtered images by their content's likeness to `image` (search by content). */
  onSimilarContent?: (image: CatalogImage) => void;
  /** Open the duplicate scan preset to `folder` (for the "not analysed yet" hint). */
  onScanDuplicates: (folder: string) => void;
  /** Images were removed or deleted: folder/tag counts and stats changed. */
  onCatalogChanged: () => void;
  /** Show all images of a series (from a stack, or again after renaming it). */
  onOpenSeries: (series: { id: number; name: string }) => void;
  /** Leave the opened series (back to the filter before). */
  onCloseSeries: () => void;
  /** Show these filters instead (e.g. everything in the folder the filter hides images of). */
  onShowFilters: (filters: Filters) => void;
  /** Series were made of the filtered folder ("📁 Ordner" menu). */
  onSeriesMade: () => void;
  /** The filtered folder was deleted with everything in it (`gone`: it worked). */
  onFolderDeleted: (folder: string, gone: boolean) => void;
  /** The filtered folder's catalog images left the catalog (files untouched). */
  onFolderRemoved: (folder: string) => void;
}

export function CatalogView({
  filters,
  tileSize,
  reloadKey,
  tags,
  onTag,
  onTagsChanged,
  upscaleOptions,
  onUpscaleStarted,
  upscaleDoneKey,
  onShowPromptImages,
  onSimilar,
  onSimilarContent,
  onScanDuplicates,
  onCatalogChanged,
  onOpenSeries,
  onCloseSeries,
  onShowFilters,
  onSeriesMade,
  onFolderDeleted,
  onFolderRemoved,
}: Props) {
  const [images, setImages] = useState<CatalogImage[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  // the shown folder without the filter: how many of its images the filter hides
  const [folderAll, setFolderAll] = useState<{ filters: Filters; total: number } | null>(null);
  const [loading, setLoading] = useState(false);
  const [lightbox, setLightbox] = useState<number | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  // size of the selection made with "alle gefilterten" (export then uses the filter)
  const [filterSelection, setFilterSelection] = useState<number | null>(null);
  const { busy, error, setError, run } = useBusy();
  const [notice, setNoticeText] = useState<string | null>(null);
  // the key of the undoable action the notice reports ("↶ Rückgängig" in the notice)
  const [noticeUndo, setNoticeUndo] = useState<string | null>(null);
  // an undoable action just finished; its notice follows right after
  const pendingUndo = useRef<string | null>(null);
  const setNotice = useCallback((text: string | null) => {
    setNoticeText(text);
    setNoticeUndo(text ? pendingUndo.current : null);
    pendingUndo.current = null;
  }, []);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    function onUndoable(event: Event) {
      pendingUndo.current = (event as CustomEvent<string>).detail;
      clearTimeout(timer);
      // an action without a notice must not lend its key to a later, unrelated one
      timer = setTimeout(() => (pendingUndo.current = null), 3000);
    }
    window.addEventListener(UNDOABLE_EVENT, onUndoable);
    return () => {
      clearTimeout(timer);
      window.removeEventListener(UNDOABLE_EVENT, onUndoable);
    };
  }, []);
  // outcome of the folder menu: kept across filter changes (a deleted folder leaves the filter)
  const [folderNote, setFolderNote] = useState<{ text: string; failed: boolean } | null>(null);
  const onFolderNote = useCallback((text: string, failed: boolean) => setFolderNote({ text, failed }), []);
  // keyboard cursor of the grid (also follows the mouse, like Darktable's hover)
  const [cursor, setCursor] = useState<number | null>(null);
  const [compareIds, setCompareIds] = useState<number[] | null>(null);
  // images whose descriptive fields are being edited
  const [fieldIds, setFieldIds] = useState<number[] | null>(null);
  const gridRef = useRef<HTMLUListElement>(null);
  const { copied, copy, pasteOptions, changePasteOptions } = useMetadataClipboard();
  // source of the similarity view; `indexed` false: no embedding stored yet
  const [similar, setSimilar] = useState<{ source: CatalogImage; indexed: boolean } | null>(null);
  // the search by content shown (`filters.content` or `filters.contentLike`)
  const [content, setContent] = useState<SemanticPage | null>(null);
  // an analysis for the search by content finished: search again
  const [analysedKey, setAnalysedKey] = useState(0);
  const lastClicked = useRef<number | null>(null);
  const requestId = useRef(0);
  // the opened series (`filters.series`) with its size and cover
  const [series, setSeries] = useState<SeriesInfo | null>(null);
  // actions on a stack (rating, tags, reject, remove, delete) reach all its images
  const [wholeStacks, setWholeStacks] = useState(true);
  // image being dragged to another place in the opened series
  const dragged = useRef<number | null>(null);
  // images whose tag suggestions are reviewed one by one
  const [reviewIds, setReviewIds] = useState<number[] | null>(null);
  // the captioner, the images of its dialog and its latest run
  const { captions, captionJob, setCaptionJob } = useCaptioner();
  const [captionIds, setCaptionIds] = useState<number[] | null>(null);
  // GIF snippets being joined
  const [gifJoinIds, setGifJoinIds] = useState<number[] | null>(null);
  const [convertImages, setConvertImages] = useState<CatalogImage[] | null>(null);
  // experimental, off unless `<GifJoin> Enabled`
  const [gifJoinEnabled, setGifJoinEnabled] = useState(false);
  // and offered by the catalog type
  const gifJoin = useFeature("gifjoin");
  // images of a video being made (`specs/bildvideo.md`), if the server can
  const [imageVideoIds, setImageVideoIds] = useState<number[] | null>(null);
  const imageVideo = useImageVideoAvailable();
  // tiles rated or rejected in the show get their new state once it ends
  const slideshow = useSlideshow();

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
      setImages((current) => (offset === 0 ? page.images : [...current, ...page.images]));
    } catch (e) {
      if (id === requestId.current) setError((e as Error).message);
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }

  useEffect(() => {
    setImages([]);
    setTotal(null);
    setFolderAll(null);
    setLightbox(null);
    setSelected(new Set());
    setNotice(null);
    setCursor(null);
    setCompareIds(null);
    setFieldIds(null);
    void load(0);
    // `load` reads the current filters; re-run whenever they (or the data) change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters, reloadKey, analysedKey]);

  useEffect(() => {
    gifJoinApi
      .status()
      .then((s) => setGifJoinEnabled(s.enabled))
      .catch(() => undefined);
  }, []);

  /** Follow the captioning run; once it ends, the loaded images get their texts. */
  function captionUpdated(job: CaptionJob) {
    const ended = captionJob?.status !== job.status && !["queued", "running"].includes(job.status);
    setCaptionJob(job);
    const ids = imagesRef.current.map((img) => img.id);
    if (ended && ids.length) refreshImages(ids);
  }

  /** An image got its texts: show them if it is loaded. */
  function captionDescribed(imageId: number) {
    if (imagesRef.current.some((img) => img.id === imageId)) refreshImages([imageId]);
  }

  // Refresh only the upscale marks: a full reload would drop the selection.
  const imagesRef = useRef(images);
  imagesRef.current = images;
  // Upscaling switches catalog images to the new file: name, size and marks change.
  useEffect(() => {
    const ids = imagesRef.current.map((img) => img.id);
    if (!upscaleDoneKey || !ids.length) return;
    refreshImages(ids);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [upscaleDoneKey]);

  /** Reload `ids` from the server and replace them in place (keeps the selection). */
  function refreshImages(ids: number[]) {
    catalogApi
      .byId(ids)
      .then((byId) => setImages((current) => current.map((img) => byId[img.id] ?? img)))
      .catch((e: Error) => setError(e.message));
  }

  /**
   * Reload the loaded tiles whose variant group may have changed: `ids` and the images
   * already in a group (merged groups change their size).
   */
  function refreshVariants(ids: number[]) {
    const changed = new Set(ids);
    const loaded = imagesRef.current.filter((img) => changed.has(img.id) || img.variant_group).map((img) => img.id);
    for (let start = 0; start < loaded.length; start += 1000) refreshImages(loaded.slice(start, start + 1000));
  }

  const onConverted = useCallback(
    (ids: number[]) => {
      refreshImages(ids);
      onCatalogChanged();
    },
    // refreshImages only uses state setters
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [onCatalogChanged],
  );

  /** Change metadata of `ids` and update the loaded images in place; false on an error. */
  function editImages(ids: number[], change: ImageEdit): Promise<boolean> {
    return run(async () => {
      const changed = await catalogApi.editImages(ids, change);
      setImages((current) => current.map((img) => (changed[img.id] ? { ...img, ...changed[img.id] } : img)));
      // several at once: say so, with "↶ Rückgängig" (one image: Strg+Z is enough)
      if (ids.length > 1) setNotice(`${describeEdit(change)} – ${ids.length} Bilder.`);
    });
  }

  // darktable-like keys in the lightbox: 0-5 stars, R reject, F1-F5 color labels
  useEffect(() => {
    if (lightbox === null) return;
    const image = images[lightbox];
    if (!image) return;
    function onKey(event: KeyboardEvent) {
      if (isTyping(event)) return;
      // S: a slideshow of the same images from this one on (Shift+S: settings first)
      if ((event.key === "s" || event.key === "S") && !event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault();
        if (!filters.rejectedOnly) slideshowOfFilter(event.shiftKey, image.id);
        return;
      }
      const edit = editForKey(event, [image]);
      if (edit) {
        event.preventDefault();
        void editImages([image.id], edit);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // editImages only uses setters and the api
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lightbox, images, filters, content]);

  function copyFrom(image: CatalogImage) {
    const snapshot: MetadataClipboard = copy(image);
    setNotice(`Metadaten von ${image.filename} kopiert: ${describeCopied(snapshot)}`);
  }

  async function pasteTo(ids: number[]) {
    if (!copied || !ids.length) return;
    await run(async () => {
      const result = await catalogApi.paste(ids, copied, pasteOptions);
      setImages((current) =>
        current.map((img) => (result.images[String(img.id)] ? { ...img, ...result.images[String(img.id)] } : img)),
      );
      onTagsChanged(result.tags);
      setNotice(`Metadaten von ${copied.filename} auf ${ids.length} Bild(er) übertragen.`);
    });
  }

  useGridKeys({
    // a show starting gets no keys of the grid meant for it (e.g. Space to pause)
    enabled: !slideshow.active && !slideshow.starting && lightbox === null && compareIds === null && fieldIds === null && reviewIds === null && captionIds === null && imageVideoIds === null && gifJoinIds === null,
    images,
    grid: gridRef,
    cursor,
    setCursor,
    selected,
    setSelected,
    canPaste: copied !== null,
    onCopy: copyFrom,
    onPaste: (ids) => void pasteTo(ids),
    onOpen: setLightbox,
    onEdit: (ids, change) => void editImages(ids, change),
  });

  /** Select every image matching the filter, loaded or not (ids from the server). */
  async function selectAllFiltered() {
    if (filters.similarTo) {
      setSelected(new Set(images.map((img) => img.id))); // the found images are all loaded
      return;
    }
    await run(async () => {
      const ids = await catalogApi.imageIds(filters);
      setSelected(new Set(ids));
      setFilterSelection(ids.length);
    });
  }

  function select(index: number, event: MouseEvent) {
    const id = images[index].id;
    setFilterSelection(null);
    setSelected((current) => {
      const next = new Set(current);
      if (event.shiftKey && lastClicked.current !== null) {
        const [from, to] = [lastClicked.current, index].sort((a, b) => a - b);
        images.slice(from, to + 1).forEach((img) => next.add(img.id));
      } else if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
    lastClicked.current = index;
  }

  function applyResult(result: TaggingResult) {
    setImages((current) =>
      current.map((img) => {
        const update = result.images[String(img.id)];
        return update ? { ...img, tags: update.tags, user_tags: update.user_tags } : img;
      }),
    );
    onTagsChanged(result.tags);
  }

  /** Add and remove tags of `ids`; false on an error. */
  function tagging(ids: number[], add: string[], remove: number[]): Promise<boolean> {
    return run(async () => applyResult(await catalogApi.tagging(ids, add, remove)));
  }

  /** Stacks are shown and "ganze Stapel" is on: a selected stack stands for all its images. */
  const stackActive = wholeStacks && filters.stackSeries && !filters.similarTo && filters.series === null;

  /** The selection with all images of the series in it, where stacks stand for series. */
  async function wholeIds(ids: number[]): Promise<number[]> {
    if (!stackActive) return ids;
    const loaded = new Map(images.map((img) => [img.id, img]));
    // images not loaded (select all filtered) may be stacks
    if (!ids.some((id) => (loaded.has(id) ? loaded.get(id)!.series : true))) return ids;
    return seriesApi.stacks(ids);
  }

  /** Run `action` with the selected ids, stacks expanded to all their images. */
  async function onSelection(action: (ids: number[]) => Promise<unknown>) {
    try {
      await action(await wholeIds([...selected]));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  /** Give the selection the tags `paths`, then clear it: the next images get selected anew. */
  async function tagSelection(paths: string[]) {
    let ids: number[];
    try {
      ids = await wholeIds([...selected]);
    } catch (e) {
      setError((e as Error).message);
      return;
    }
    if (!(await tagging(ids, paths, []))) return; // keep the selection to try again
    setSelected(new Set());
    const names = paths.map((p) => `„${p.replaceAll("|", " › ")}“`).join(", ");
    setNotice(`${paths.length === 1 ? "Tag" : "Tags"} ${names} an ${ids.length} Bild(er) vergeben.`);
  }

  /** Drop `gone` from the loaded images and the selection. */
  function dropImages(gone: Set<number>) {
    setImages((current) => current.filter((img) => !gone.has(img.id)));
    setTotal((t) => (t === null ? t : t - gone.size));
    setSelected(new Set());
    onCatalogChanged();
  }

  /** `[...selected]` with whole stacks; null (and an error shown) when that fails. */
  async function selectionIds(): Promise<number[] | null> {
    try {
      return await wholeIds([...selected]);
    } catch (e) {
      setError((e as Error).message);
      return null;
    }
  }

  // tiles rated or rejected in the show get their new state once it ends
  const refreshEdited = (ids: number[]) => refreshImages(ids);

  /**
   * A slideshow over every image of the filter (never the rejected ones), or the loaded
   * ones of a ranking; `dialog`: settings first; `startId`: from this image on (lightbox).
   */
  function slideshowOfFilter(dialog: boolean, startId: number | null = null) {
    const source =
      filters.similarTo || content
        ? // the ranking exists only as the loaded pages
          { label: "die geladenen Treffer", ids: async () => images.map((img) => img.id) }
        : filterSource(filters);
    slideshow.start(source, { dialog, startId, onEdited: refreshEdited });
  }

  /** A slideshow over the selection (stacks with all their images) in the order of the grid. */
  function slideshowOfSelection(dialog: boolean) {
    const grid = images.map((img) => img.id);
    const ids = [...selected];
    slideshow.start(
      {
        label: ids.length === 1 ? "das ausgewählte Bild" : `die ${ids.length.toLocaleString("de-DE")} ausgewählten Bilder`,
        // a selected stack plays all its images in series order, where the stack is
        ids: async () => {
          const ordered = inGridOrder(ids, grid);
          return stackActive ? seriesApi.stacks(ordered, true) : ordered;
        },
      },
      { dialog, onEdited: refreshEdited },
    );
  }

  const selectedImages = useMemo(() => images.filter((img) => selected.has(img.id)), [images, selected]);
  const reload = () => void load(0);
  // taken back (notice, Strg+Z or the history): show what happened, load anew
  const onUndone = useRef<(result: UndoResult) => void>(() => {});
  onUndone.current = (result) => {
    setNotice(describeUndo(result));
    reload();
    onCatalogChanged();
  };
  useEffect(() => {
    const listener = (event: Event) => onUndone.current((event as CustomEvent<UndoResult>).detail);
    window.addEventListener(UNDONE_EVENT, listener);
    return () => window.removeEventListener(UNDONE_EVENT, listener);
  }, []);
  // Strg+Z: the newest action of this window (not while typing)
  const undoLast = useRef<() => void>(() => {});
  undoLast.current = () =>
    void run(async () => {
      if (!(await undoLastOwn())) setNotice("Nichts mehr zurückzunehmen in diesem Fenster (⚙ → Verlauf zeigt alle).");
    });
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.shiftKey || event.altKey || event.key.toLowerCase() !== "z") return;
      const target = event.target as HTMLElement | null;
      if (target?.closest("input, textarea, select, [contenteditable='true']")) return;
      event.preventDefault();
      undoLast.current();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const { restoreOriginals, removeSelected, deleteSelected, detachCompanions, joinPair } = useRemovalActions({
    images,
    selectedCount: selected.size,
    selectionIds,
    run,
    setError,
    setNotice,
    dropImages,
    refreshImages,
    reload,
  });
  const seriesActions = useSeriesActions({
    filters,
    series,
    images,
    total,
    selected,
    selectedImages,
    stackActive,
    run,
    setNotice,
    setSelected,
    setCursor,
    setImages,
    reload,
    onOpenSeries,
    onCloseSeries,
  });
  const { joinPlan, fullyLoaded, moveInSeries } = seriesActions;

  const tagIds = useMemo(() => new Map(tags.map((t) => [t.path, t.id])), [tags]);
  const tileActions: TileActions = useStableActions({
    hover: (index: number) => setCursor(index),
    select,
    open: (index: number) => setLightbox(index),
    tag: onTag,
    rate: (image: CatalogImage, rating: number) => void editImages([image.id], { rating }),
    reject: (image: CatalogImage) => void editImages([image.id], { rejected: !image.rejected }),
    removeTag: (image: CatalogImage, path: string) => {
      const tagId = tagIds.get(path);
      if (tagId !== undefined) void tagging([image.id], [], [tagId]);
    },
    openSeries: (image: CatalogImage) => image.series && onOpenSeries({ id: image.series.id, name: image.series.name }),
    dragStart: (image: CatalogImage) => {
      dragged.current = image.id;
    },
    dropOn: (image: CatalogImage) => {
      const id = dragged.current;
      dragged.current = null;
      if (id === null || id === image.id || !series) return;
      const moved = selected.has(id) ? new Set(selected) : new Set([id]);
      if (!moved.has(image.id)) void moveInSeries(moved, image.id);
    },
  });
  const selectedIds = useMemo(() => [...selected], [selected]);
  const allFiltered = filterSelection !== null && selected.size === filterSelection;

  // a video replaced by a browser-playable version has a new name, size and file type
  const baseItems: LightboxItem[] = useMemo(
    () => images.map((img) => catalogLightboxItem(img, (id) => onConverted([id]))),
    [images, onConverted],
  );

  // only the open image gets its (editable) side panel
  const current = lightbox === null ? null : images[lightbox];
  const items: LightboxItem[] =
    current && lightbox !== null
      ? baseItems.map((item, i) =>
          i === lightbox
            ? {
                ...item,
                panel: (
                  <ImageInfoPanel
                    image={current}
                    tags={tags}
                    busy={busy}
                    onEdit={(change) => void editImages([current.id], change)}
                    onAddTag={(path) => void tagging([current.id], [path], [])}
                    onRemoveTag={(path) => {
                      const tagId = tagIds.get(path);
                      if (tagId !== undefined) void tagging([current.id], [], [tagId]);
                    }}
                    onSimilar={onSimilar}
                    onEditFields={(image) => setFieldIds([image.id])}
                    onShowPromptImages={onShowPromptImages}
                    onPromptSuggestionsChanged={() => refreshImages([current.id])}
                    onRestoreOriginal={(image) => void restoreOriginals([image.id])}
                    onDetachCompanion={(image) => void detachCompanions([image.id])}
                  />
                ),
              }
            : item,
        )
      : baseItems;

  return (
    <>
      <div className="mb-3 flex items-start gap-3">
        <p className="min-w-0 text-sm text-neutral-400">
          {total === null ? "lädt …" : `${total.toLocaleString("de-DE")} Bilder`}
          {total !== null && images.length < total && ` · ${images.length} geladen`}
          {total !== null && folderAll && folderAll.total > total && (
            <span className="text-amber-300/90">
              {" "}
              · {(folderAll.total - total).toLocaleString("de-DE")} von {folderAll.total.toLocaleString("de-DE")} im Ordner
              durch den Filter ausgeblendet{" "}
              <button
                type="button"
                onClick={() => onShowFilters(folderAll.filters)}
                className="text-sky-400 hover:text-sky-300"
                title="Alle Bilder dieses Ordners zeigen: jede Bewertung, auch abgelehnte und fehlende; die übrigen Filter zurückgesetzt"
              >
                alle zeigen
              </button>
            </span>
          )}
          {images.length > 0 && selected.size === 0 && (
            <span
              className="hidden text-neutral-600 md:inline"
              title={
                "Pfeiltasten: Cursor (Shift: Auswahl erweitern) · Leertaste: auswählen · Strg+A: alle\n" +
                "Enter: Vollbild · Esc: Auswahl aufheben · 0–5 / R / F1–F5: Auswahl oder Bild unter dem Cursor"
              }
            >
              {" "}
              · Strg/Shift+Klick oder ☐ wählt Bilder zum Taggen aus · ⌨ Tasten wie in Darktable
            </span>
          )}
        </p>
        <div className="ml-auto flex shrink-0 items-start gap-2">
          <button
            type="button"
            disabled={!total || filters.rejectedOnly || slideshow.starting}
            onClick={(e) => slideshowOfFilter(e.shiftKey)}
            title={
              filters.rejectedOnly
                ? "Der Filter zeigt nur abgelehnte Bilder – die laufen nie in einer Diashow"
                : "Diashow über alle Bilder des Filters (ohne abgelehnte), auch wenn Bilder ausgewählt sind · Shift+Klick: Einstellungen"
            }
            className="rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-200 hover:bg-neutral-800 disabled:opacity-50"
          >
            ▶ Diashow
          </button>
          {filters.folder && !filters.series && (
            <FolderActions
              folder={filters.folder}
              onSeriesMade={onSeriesMade}
              onFolderDeleted={onFolderDeleted}
              onFolderRemoved={onFolderRemoved}
              onNote={onFolderNote}
            />
          )}
        </div>
      </div>
      {folderNote && (
        <p
          className={`mb-3 flex items-center gap-3 rounded-lg border px-4 py-2 text-sm ${
            folderNote.failed
              ? "border-red-900 bg-red-950/60 text-red-200"
              : "border-emerald-900 bg-emerald-950/40 text-emerald-200"
          }`}
          role="status"
          aria-label="Ordner"
        >
          {folderNote.text}
          <button type="button" onClick={() => setFolderNote(null)} className="ml-auto opacity-70 hover:opacity-100" aria-label="Meldung schließen">
            ✕
          </button>
        </p>
      )}
      {notice && (
        <p className="mb-3 flex items-center gap-3 rounded-lg border border-emerald-900 bg-emerald-950/40 px-4 py-2 text-sm text-emerald-200" role="status">
          {notice}
          {noticeUndo && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void run(async () => void (await undoGroup(noticeUndo)))}
              className="rounded-md border border-emerald-800 px-2 py-0.5 text-emerald-100 hover:bg-emerald-900/60 disabled:opacity-50"
              title="Diese Aktion zurücknehmen (Strg+Z)"
            >
              ↶ Rückgängig
            </button>
          )}
          <button type="button" onClick={() => setNotice(null)} className="ml-auto text-emerald-400 hover:text-emerald-200" aria-label="Meldung schließen">
            ✕
          </button>
        </p>
      )}
      {error && (
        <p className="mb-3 rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>
      )}
      {filters.series && series && (
        <SeriesBanner
          series={series}
          busy={busy}
          onBack={onCloseSeries}
          onRename={() => void seriesActions.renameSeries()}
          onDissolve={() => void seriesActions.dissolveSeries()}
          onSelect={(ids) => setSelected(new Set(ids))}
        />
      )}
      {filters.series && total !== null && !series && !loading && (
        <p className="mb-3 text-sm text-neutral-400">
          Diese Serie gibt es nicht mehr.{" "}
          <button type="button" onClick={onCloseSeries} className="text-sky-400 hover:text-sky-300">
            ← Zurück
          </button>
        </p>
      )}
      {similar && (
        <SimilarBanner source={similar.source} indexed={similar.indexed} onScanDuplicates={onScanDuplicates} />
      )}
      {captionJob && (
        // floats above the selection bar, so it is seen wherever the grid is scrolled to
        <div className="fixed right-4 bottom-40 z-40 w-[30rem] max-w-[calc(100vw-2rem)] rounded-lg bg-neutral-950 shadow-2xl [&>*]:mb-0">
          <CaptionBanner
            job={captionJob}
            onUpdate={captionUpdated}
            onDescribed={captionDescribed}
            onDismiss={() => setCaptionJob(null)}
          />
        </div>
      )}
      {content && <ContentBanner page={content} onAnalysed={() => setAnalysedKey((k) => k + 1)} />}
      {total === 0 && (!similar || similar.indexed) && (!content || (content.analysed > 0 && content.indexed)) && (
        <p className="py-16 text-center text-neutral-500">
          {similar ? "Keine ähnlichen Bilder – Schwelle in der Filterleiste lockern." : "Keine Bilder für diese Filter."}
        </p>
      )}
      <ul ref={gridRef} className="grid gap-3" style={{ gridTemplateColumns: gridColumns(tileSize) }}>
        {images.map((image, i) => (
          // tiles off screen skip layout and painting (thousands of them after scrolling)
          <li key={image.id} className="[content-visibility:auto]" style={{ containIntrinsicSize: `auto ${tileSize + 110}px` }}>
            <GridTile
              image={image}
              index={i}
              size={tileSize}
              selected={selected.has(image.id)}
              current={cursor === i}
              seriesView={filters.series !== null}
              stacked={filters.stackSeries && !filters.similarTo}
              actions={tileActions}
            />
          </li>
        ))}
      </ul>
      {total !== null && (
        <LoadMore
          remaining={total - images.length}
          pageSize={PAGE_SIZE}
          loading={loading}
          paused={error !== null}
          onLoad={() => void load(images.length)}
        />
      )}
      {selected.size > 0 && (
        <SelectionBar
          selected={selectedImages}
          ids={selectedIds}
          // a ranking by content has no end: "all" are the loaded images
          total={content ? images.length : (total ?? selected.size)}
          exportTarget={allFiltered ? { filter: filters } : { image_ids: selectedIds }}
          tags={tags}
          busy={busy}
          upscaleOptions={upscaleOptions}
          copied={copied}
          pasteOptions={pasteOptions}
          onAddTag={(paths) => void tagSelection(paths)}
          onRemoveTag={(tagId) => void onSelection((ids) => tagging(ids, [], [tagId]))}
          onClear={() => setSelected(new Set())}
          onSelectPage={() => {
            setFilterSelection(null);
            setSelected(new Set(images.map((img) => img.id)));
          }}
          onSelectAll={() => void selectAllFiltered()}
          onEdit={(change) => void onSelection((ids) => editImages(ids, change))}
          onCompare={() => setCompareIds(selectedImages.map((img) => img.id))}
          onSlideshow={slideshow.starting ? undefined : slideshowOfSelection}
          onSimilar={onSimilar}
          onSimilarContent={onSimilarContent}
          onUpscaleStarted={onUpscaleStarted}
          onEditFields={() => setFieldIds([...selected])}
          onCopy={copyFrom}
          onPaste={() => void pasteTo([...selected])}
          onPasteOptions={changePasteOptions}
          onRemove={() => void removeSelected()}
          onDelete={() => void deleteSelected()}
          onRestoreOriginal={() => void restoreOriginals([...selected])}
          onJoinPair={joinablePair(selectedImages) ? () => void joinPair(selectedImages) : undefined}
          onMakeSeries={() => void seriesActions.makeSeries()}
          onLeaveSeries={() => void seriesActions.leaveSeries()}
          onSetCover={filters.series ? () => void seriesActions.setCover() : undefined}
          join={joinPlan ? { name: joinPlan.target.name, merged: joinPlan.mergeIds.length, onJoin: () => void seriesActions.joinSeries() } : undefined}
          onSplit={filters.series && series ? () => void seriesActions.splitSeries() : undefined}
          order={
            filters.series && fullyLoaded
              ? { can: seriesActions.canMove, onMove: seriesActions.moveSelected }
              : undefined
          }
          wholeStacks={
            filters.stackSeries && !filters.similarTo && filters.series === null && selectedImages.some((img) => img.series)
              ? {
                  on: wholeStacks,
                  images: selectedImages.reduce((sum, img) => sum + (img.series ? img.series.size - 1 : 0), selectedImages.length),
                  onChange: setWholeStacks,
                }
              : undefined
          }
          onSuggestTags={onSimilarContent ? () => setReviewIds([...selected]) : undefined}
          onDescribe={captions?.available ? () => setCaptionIds([...selected]) : undefined}
          onJoinGifs={gifJoinEnabled && gifJoin ? () => setGifJoinIds([...selected]) : undefined}
          onImageVideo={imageVideo ? () => void onSelection(async (ids) => setImageVideoIds(ids)) : undefined}
          onConvertPsd={() => setConvertImages(selectedImages.filter((img) => /\.psd$/i.test(img.filename)))}
          onMarkVariants={() =>
            void onSelection(async (ids) => {
              const group = await duplicatesApi.markVariants(ids);
              refreshVariants(ids);
              setNotice(
                `${ids.length} Bilder als Varianten markiert (Gruppe mit ${group.images} Bildern): der Duplikat-Scan meldet sie nicht mehr untereinander.`,
              );
            })
          }
          onUnmarkVariants={() =>
            void onSelection(async (ids) => {
              const { removed } = await duplicatesApi.unmarkVariants(ids);
              refreshVariants(ids);
              setNotice(removed ? `${removed} Bilder aus ihrer Variantengruppe genommen.` : "Keines der Bilder war als Variante markiert.");
            })
          }
        />
      )}
      <Suspense fallback={null}>
        {fieldIds !== null && (
          <MetadataDialog
            images={images.filter((img) => fieldIds.includes(img.id))}
            busy={busy}
            onSave={(change) => void editImages(fieldIds, change).then((ok) => ok && setFieldIds(null))}
            onClose={() => setFieldIds(null)}
          />
        )}
        {reviewIds !== null && (
          <TagReviewDialog
            ids={reviewIds}
            onClose={(done) => {
              setReviewIds(null);
              if (!done) return;
              applyResult(done.result);
              setNotice(done.summary);
            }}
          />
        )}
        {captionIds !== null && captions && (
          <CaptionDialog
            ids={captionIds}
            status={captions}
            onClose={(job) => {
              setCaptionIds(null);
              if (job) setCaptionJob(job);
            }}
          />
        )}
        {convertImages !== null && (
          <ConvertDialog images={convertImages} onConverted={onConverted} onClose={() => setConvertImages(null)} />
        )}
        {gifJoinIds !== null && (
          <GifJoinDialog
            ids={gifJoinIds}
            onClose={(job) => {
              setGifJoinIds(null);
              if (!job) return;
              setNotice(`${job.filename} wurde angelegt.`);
              void load(0);
            }}
          />
        )}
        {imageVideoIds !== null && (
          <ImageVideoDialog
            ids={imageVideoIds}
            scope={`${imageVideoIds.length} ausgewählten Bildern`}
            onClose={(job) => {
              setImageVideoIds(null);
              if (!job) return;
              setNotice(`${job.filename} wurde angelegt.`);
              void load(0);
            }}
          />
        )}
        {compareIds !== null && (
          <CompareView
            images={compareIds.map((id) => images.find((img) => img.id === id)).filter((img) => img !== undefined)}
            onEdit={(ids, change) => void editImages(ids, change)}
            onClose={() => setCompareIds(null)}
          />
        )}
      </Suspense>
      {lightbox !== null && (
        <Lightbox items={items} index={lightbox} onIndex={setLightbox} onClose={() => setLightbox(null)} />
      )}
    </>
  );
}
