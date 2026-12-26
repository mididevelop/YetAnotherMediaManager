import { formatClock, formatCount, Lightbox, type LightboxItem, plural } from "@yamm/ui";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { artistsApi, catalogApi, duplicatesApi, gifJoinApi, seriesApi } from "../api";
import { useFeature } from "../catalog";
import { gridColumns } from "../grid";
import { useAlbumActions } from "../hooks/useAlbumActions";
import { useBusy } from "../hooks/useBusy";
import { useCaptioner } from "../hooks/useCaptioner";
import { PAGE_SIZE, useCatalogPages } from "../hooks/useCatalogPages";
import type { Collections } from "../hooks/useCollections";
import { useGridKeys } from "../hooks/useGridKeys";
import { useMetadataClipboard } from "../hooks/useMetadataClipboard";
import { useRemovalActions } from "../hooks/useRemovalActions";
import { useSeriesActions } from "../hooks/useSeriesActions";
import { useStableActions } from "../hooks/useStableActions";
import { useUndoNotice } from "../hooks/useUndoNotice";
import { useImageVideoAvailable } from "../imagevideo/useImageVideo";
import { editForKey, isTyping } from "../keys";
import { lazyNamed } from "../lazyNamed";
import { joinablePair } from "../pairs";
import { inGridOrder } from "../slideshow/playlist.ts";
import { collectionSource, filterSource, useSlideshow, type SlideshowSource } from "../slideshow/useSlideshow";
import type {
  CaptionJob,
  CatalogImage,
  Filters,
  ImageEdit,
  MetadataClipboard,
  Tag,
  TaggingResult,
  UpscaleJob,
  UpscaleOptions,
} from "../types";
import { AlbumBanner } from "./AlbumBanner";
import type { ArrangeActions, SeriesJoin } from "./ArrangeEntries";
import { CaptionBanner } from "./CaptionBanner";
import { catalogLightboxItem } from "./catalogLightbox";
import { CatalogHeader } from "./catalogView/CatalogHeader";
import { CatalogNotices } from "./catalogView/CatalogNotices";
import { describeEdit } from "./catalogView/describeEdit";
import { ContentBanner } from "./ContentBanner";
import { describeCopied } from "./CopyPasteControls";
import { GridTile, type TileActions } from "./GridTile";
import { ImageInfoPanel } from "./ImageInfoPanel";
import { LoadMore } from "./LoadMore";
import { SelectionBar } from "./SelectionBar";
import { SelectionMenu } from "./SelectionMenu";
import { SeriesBanner } from "./SeriesBanner";
import { SimilarBanner } from "./SimilarBanner";

// loaded on first use (keeps the main bundle small)
const AlbumDialog = lazyNamed(() => import("./AlbumDialog"), "AlbumDialog");
const CompareView = lazyNamed(() => import("./CompareView"), "CompareView");
const MetadataDialog = lazyNamed(() => import("./MetadataDialog"), "MetadataDialog");
const TagReviewDialog = lazyNamed(() => import("./TagReviewDialog"), "TagReviewDialog");
const CaptionDialog = lazyNamed(() => import("./CaptionDialog"), "CaptionDialog");
const GifJoinDialog = lazyNamed(() => import("./GifJoinDialog"), "GifJoinDialog");
const ImageVideoDialog = lazyNamed(() => import("./ImageVideoDialog"), "ImageVideoDialog");
const ZipExportDialog = lazyNamed(() => import("./ZipExportDialog"), "ZipExportDialog");
const ConvertDialog = lazyNamed(() => import("./ConvertDialog"), "ConvertDialog");
const RepairDialog = lazyNamed(() => import("./RepairDialog"), "RepairDialog");
const RenameSelection = lazyNamed(() => import("./RenameDialog"), "RenameSelection");
// Leaflet only once a map is opened
const LocationDialog = lazyNamed(() => import("./LocationDialog"), "LocationDialog");

/** The dialog open over the grid; only one at a time. */
type CatalogDialog =
  | { kind: "compare" | "fields" | "album" | "review" | "caption" | "gifJoin" | "imageVideo" | "rename"; ids: number[] }
  | { kind: "convert" | "repair"; images: CatalogImage[] }
  | { kind: "location"; ids: number[]; images: CatalogImage[] }
  | { kind: "zip"; ids: number[]; upscaled: number };

/** Dialogs about the images shown: closed when other images are loaded. */
const SHOWN_IMAGES = new Set<CatalogDialog["kind"]>(["compare", "fields", "album"]);

interface Props {
  filters: Filters;
  /** Change the filter (the series toggle and the sort order above the grid). */
  onFiltersChange: (patch: Partial<Filters>) => void;
  /** images in the catalog (`null`: still loading): "N Bilder von M" */
  catalogTotal: number | null;
  /** the tile size slider, shown above the grid */
  tileSlider?: ReactNode;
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
  /** Show the images of a variant group (from the badge of a tile). */
  onOpenVariants: (group: { id: number; size: number }) => void;
  /** Leave the opened series (back to the filter before). */
  onCloseSeries: () => void;
  /** The saved filters and albums of the catalog. */
  collections: Collections;
  /** Leave the opened album (back to the filter before). */
  onCloseAlbum: () => void;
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
  onFiltersChange,
  catalogTotal,
  tileSlider,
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
  onOpenVariants,
  onCloseSeries,
  collections,
  onCloseAlbum,
  onShowFilters,
  onSeriesMade,
  onFolderDeleted,
  onFolderRemoved,
}: Props) {
  const [lightbox, setLightbox] = useState<number | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  // size of the selection made with "alle gefilterten" (export then uses the filter)
  const [filterSelection, setFilterSelection] = useState<number | null>(null);
  const { busy, error, setError, run } = useBusy();
  const nameTags = useFeature("name_tags");

  /** Make the one selected image the cover of an artist (tab "Artists"). */
  async function setArtistCover(path: string) {
    const image = [...selected][0];
    const tag = tags.find((t) => t.path.toLowerCase() === path.toLowerCase());
    if (image === undefined || !tag) return;
    try {
      await artistsApi.change(tag.id, { cover_id: image });
      setNotice(`Titelbild von „${tag.name}“ gesetzt.`);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const { images, setImages, total, setTotal, folderAll, loading, similar, content, series, load, clear } =
    useCatalogPages({ filters, setError });
  // taken back (notice, Strg+Z or the history): load anew
  const { notice, noticeUndo, setNotice, undoNotice } = useUndoNotice({
    run,
    onUndone: () => {
      void load(0);
      onCatalogChanged();
    },
  });
  // outcome of the folder menu: kept across filter changes (a deleted folder leaves the filter)
  const [folderNote, setFolderNote] = useState<{ text: string; failed: boolean } | null>(null);
  const onFolderNote = useCallback((text: string, failed: boolean) => setFolderNote({ text, failed }), []);
  // keyboard cursor of the grid (also follows the mouse, like Darktable's hover)
  const [cursor, setCursor] = useState<number | null>(null);
  // the one dialog open over the grid, with the images it works on
  const [dialog, setDialog] = useState<CatalogDialog | null>(null);
  const closeDialog = useCallback(() => setDialog(null), []);
  const gridRef = useRef<HTMLUListElement>(null);
  const { copied, copy, pasteOptions, changePasteOptions } = useMetadataClipboard();
  // an analysis for the search by content finished: search again
  const [analysedKey, setAnalysedKey] = useState(0);
  const lastClicked = useRef<number | null>(null);
  // the context menu of the selection, at the point of the right click (spec: kontextmenue)
  const [menuAt, setMenuAt] = useState<{ x: number; y: number } | null>(null);
  const closeMenu = useCallback(() => setMenuAt(null), []);
  // the context menu asks the selection bar to open "Dateien" (upscaling videos)
  const [filesMenuRequest, setFilesMenuRequest] = useState(0);
  // actions on a stack (rating, tags, reject, remove, delete) reach all its images
  const [wholeStacks, setWholeStacks] = useState(true);
  // image being dragged to another place in the opened series
  const dragged = useRef<number | null>(null);
  // the captioner and its latest run
  const { captions, captionJob, setCaptionJob } = useCaptioner();
  // experimental, off unless `<GifJoin> Enabled`
  const [gifJoinEnabled, setGifJoinEnabled] = useState(false);
  // and offered by the catalog type
  const gifJoin = useFeature("gifjoin");
  const captioner = useFeature("captioner");
  const gps = useFeature("gps");
  // videos from images (`specs/bildvideo.md`), if the server can
  const imageVideo = useImageVideoAvailable();
  // tiles rated or rejected in the show get their new state once it ends
  const slideshow = useSlideshow();

  // what the grid was loaded for, and whether changed data waits for the lightbox to close
  const loadedFor = useRef<{ filters: Filters; analysedKey: number } | null>(null);
  const reloadDue = useRef(false);
  const lightboxOpen = useRef(false);
  lightboxOpen.current = lightbox !== null;

  /** Load the first page anew and forget everything that belonged to the old images. */
  function loadAnew() {
    loadedFor.current = { filters, analysedKey };
    reloadDue.current = false;
    clear();
    setLightbox(null);
    setSelected(new Set());
    setNotice(null);
    setCursor(null);
    // dialogs about the shown images close; running ones (captions, videos, …) stay
    setDialog((open) => (open && SHOWN_IMAGES.has(open.kind) ? null : open));
    void load(0);
  }

  useEffect(() => {
    const before = loadedFor.current;
    // only the data changed (a video was made, an import ended): do not take away the open image
    if (lightboxOpen.current && before?.filters === filters && before.analysedKey === analysedKey) {
      reloadDue.current = true;
      return;
    }
    loadAnew();
    // `loadAnew` reads the current filters; re-run whenever they (or the data) change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters, reloadKey, analysedKey]);

  useEffect(() => {
    if (lightbox === null && reloadDue.current) loadAnew();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lightbox]);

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

  /** A dialog made a new file (joined GIF, video): note it and load the grid again. */
  function onFileMade(job: { filename: string | null } | null) {
    setDialog(null);
    if (!job) return;
    setNotice(`${job.filename} wurde angelegt.`);
    void load(0);
  }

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
    if (lightbox === null || slideshow.filming) return;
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
    enabled: !slideshow.active && !slideshow.starting && lightbox === null && dialog === null,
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
        return update ? { ...img, tags: update.tags, user_tags: update.user_tags, name_tags: update.name_tags } : img;
      }),
    );
    onTagsChanged(result.tags);
  }

  /** Add and remove tags of `ids`; false on an error. */
  function tagging(ids: number[], add: string[], remove: number[]): Promise<boolean> {
    return run(async () => applyResult(await catalogApi.tagging(ids, add, remove)));
  }

  /** Stacks are shown and "ganze Stapel" is on: a selected stack stands for all its images. */
  const stackActive = wholeStacks && filters.stackSeries && !filters.similarTo && filters.series === null && filters.album === null;

  /** The selection with all images of the series in it, where stacks stand for series. */
  async function wholeIds(ids: number[]): Promise<number[]> {
    if (!stackActive) return ids;
    const loaded = new Map(images.map((img) => [img.id, img]));
    // images not loaded (select all filtered) may be stacks
    if (!ids.some((id) => (loaded.has(id) ? loaded.get(id)!.series : true))) return ids;
    return seriesApi.stacks(ids);
  }

  /** Open the position dialog for the selection (all of it, also beyond the loaded pages). */
  function setLocation() {
    void onSelection(async (ids) => setDialog({ kind: "location", ids, images: selectedImages }));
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

  /** Every image of the filter (never the rejected ones), or the loaded ones of a ranking. */
  function showSource(): SlideshowSource {
    if (filters.similarTo || content) {
      // the ranking exists only as the loaded pages
      return { label: "die geladenen Treffer", ids: async () => images.map((img) => img.id) };
    }
    // an album with its own settings, in the order and narrowed as shown
    return album ? { ...collectionSource(album), ids: filterSource(filters).ids } : filterSource(filters);
  }

  /** A slideshow over the filter; `dialog`: settings first; `startId`: from this image on (lightbox). */
  function slideshowOfFilter(dialog: boolean, startId: number | null = null) {
    slideshow.start(showSource(), { dialog, startId, onEdited: refreshEdited, onCollectionChanged: collections.reload });
  }

  /** The selection in the order of the grid; a stack stands for its images in series order, where it is. */
  async function selectionInOrder(): Promise<number[]> {
    const ordered = inGridOrder(selected, images.map((img) => img.id));
    return stackActive ? seriesApi.stacks(ordered, true) : ordered;
  }

  /** A slideshow over the selection (stacks with all their images) in the order of the grid. */
  function slideshowOfSelection(dialog: boolean) {
    const count = selected.size;
    slideshow.start(
      {
        label: count === 1 ? "das ausgewählte Bild" : `die ${formatCount(count)} ausgewählten Bilder`,
        ids: selectionInOrder,
      },
      { dialog, onEdited: refreshEdited },
    );
  }

  const selectedImages = useMemo(() => images.filter((img) => selected.has(img.id)), [images, selected]);
  const reload = () => void load(0);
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
  const albumActions = useAlbumActions({
    filters,
    collections,
    images,
    total,
    selected,
    run,
    setNotice,
    setSelected,
    setImages,
    setTotal,
    reload,
  });
  const { album } = albumActions;
  // the grid shows the order of the album (a ranking by content or likeness does not)
  const albumOrder = filters.album !== null && filters.order === "album" && !content && !similar;
  // and no filter hides images of it: the tiles can tell their places
  const albumPlaces = albumOrder && album !== undefined && album.images === total;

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
    openVariants: (image: CatalogImage) => image.variant_group && onOpenVariants(image.variant_group),
    dragStart: (image: CatalogImage) => {
      dragged.current = image.id;
    },
    dropOn: (image: CatalogImage) => {
      const id = dragged.current;
      dragged.current = null;
      if (id === null || id === image.id) return;
      const moved = selected.has(id) ? new Set(selected) : new Set([id]);
      if (moved.has(image.id)) return;
      if (series) void moveInSeries(moved, image.id);
      else if (albumOrder) void albumActions.reorder.move(moved, image.id);
    },
    menu: (index: number, event: MouseEvent) => {
      // a right click outside the selection selects only that image first
      const id = images[index].id;
      if (!selected.has(id)) {
        setFilterSelection(null);
        setSelected(new Set([id]));
        lastClicked.current = index;
      }
      setMenuAt({ x: event.clientX, y: event.clientY });
    },
  });
  const selectedIds = useMemo(() => [...selected], [selected]);
  const allFiltered = filterSelection !== null && selected.size === filterSelection;

  // "Ordnen": the same in the selection bar and the context menu
  const arrange: ArrangeActions = {
    onAddToAlbum: () => void run(async () => setDialog({ kind: "album", ids: await selectionInOrder() })),
    onMakeSeries: () => void seriesActions.makeSeries(),
    onLeaveSeries: () => void seriesActions.leaveSeries(),
    onJoinPair: joinablePair(selectedImages) ? () => void joinPair(selectedImages) : undefined,
    onMarkVariants: () =>
      void onSelection(async (ids) => {
        const group = await duplicatesApi.markVariants(ids);
        refreshVariants(ids);
        setNotice(
          `${ids.length} Bilder als Varianten markiert (Gruppe mit ${group.images} Bildern): der Duplikat-Scan meldet sie nicht mehr untereinander.`,
        );
      }),
    onUnmarkVariants: () =>
      void onSelection(async (ids) => {
        const { removed } = await duplicatesApi.unmarkVariants(ids);
        refreshVariants(ids);
        setNotice(removed ? `${removed} Bilder aus ihrer Variantengruppe genommen.` : "Keines der Bilder war als Variante markiert.");
      }),
  };
  const join: SeriesJoin | undefined = joinPlan
    ? { name: joinPlan.target.name, merged: joinPlan.mergeIds.length, onJoin: () => void seriesActions.joinSeries() }
    : undefined;

  /** Take a video's poster frame (`null`: YAMM chooses it); its tile and thumbnails follow. */
  const onPoster = useCallback(
    (id: number, seconds: number | null) =>
      void run(async () => {
        const { poster_time } = await catalogApi.setPoster(id, seconds);
        setImages((current) => current.map((img) => (img.id === id ? { ...img, poster_time } : img)));
        setNotice(
          poster_time == null
            ? "YAMM wählt das Vorschaubild des Videos wieder selbst."
            : `Vorschaubild bei ${formatClock(poster_time)} gesetzt; Ähnlichkeits- und Inhaltssuche lesen es bei der nächsten Analyse neu.`,
        );
      }),
    // run only uses state setters
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  // a video replaced by a browser-playable version has a new name, size and file type
  const baseItems: LightboxItem[] = useMemo(
    () => images.map((img) => catalogLightboxItem(img, (id) => onConverted([id]), onPoster)),
    [images, onConverted, onPoster],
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
                    onEditFields={(image) => setDialog({ kind: "fields", ids: [image.id] })}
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
      <CatalogHeader
        total={total}
        catalogTotal={catalogTotal}
        tileSlider={tileSlider}
        loaded={images.length}
        filters={filters}
        onFiltersChange={onFiltersChange}
        folderAll={folderAll}
        onShowFilters={onShowFilters}
        rejectedOnly={filters.rejectedOnly}
        slideshowReady={slideshow.ready}
        onSlideshow={(dialog) => slideshowOfFilter(dialog)}
        onVideo={slideshow.makeVideo && (() => slideshow.makeVideo?.(showSource()))}
        folder={filters.folder && !filters.series ? filters.folder : null}
        onSeriesMade={onSeriesMade}
        onFolderDeleted={onFolderDeleted}
        onFolderRemoved={onFolderRemoved}
        onFolderNote={onFolderNote}
      />
      <CatalogNotices
        folderNote={folderNote}
        onCloseFolderNote={() => setFolderNote(null)}
        notice={notice}
        undoable={noticeUndo !== null}
        busy={busy}
        onUndo={undoNotice}
        onCloseNotice={() => setNotice(null)}
        error={error}
      />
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
      {filters.album && (album || collections.list === null) && (
        <AlbumBanner
          name={album?.name ?? filters.album.name}
          images={album?.images ?? null}
          ordered={albumOrder}
          busy={busy}
          onBack={onCloseAlbum}
          onSort={(by) => void albumActions.sort(by)}
          onShowOrder={() => onShowFilters({ ...filters, order: "album", content: "", contentLike: null })}
        />
      )}
      {filters.album && !album && collections.list !== null && (
        <p className="mb-3 text-sm text-neutral-400">
          Dieses Album gibt es nicht mehr.{" "}
          <button type="button" onClick={onCloseAlbum} className="text-sky-400 hover:text-sky-300">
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
          {similar
            ? "Keine ähnlichen Bilder – Schwelle in der Filterleiste lockern."
            : album?.images === 0
              ? "Das Album ist noch leer."
              : "Keine Bilder für diese Filter."}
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
              stacked={filters.stackSeries && !filters.similarTo && filters.album === null}
              sortable={filters.series !== null || albumOrder}
              albumPlace={albumPlaces ? i + 1 : undefined}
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
          onCompare={() => setDialog({ kind: "compare", ids: selectedImages.map((img) => img.id) })}
          onSlideshow={slideshow.starting ? undefined : slideshowOfSelection}
          onSimilar={onSimilar}
          onSimilarContent={onSimilarContent}
          onUpscaleStarted={onUpscaleStarted}
          onVideosUpscaled={onConverted}
          onEditFields={() => setDialog({ kind: "fields", ids: [...selected] })}
          onCopy={copyFrom}
          onPaste={() => void pasteTo([...selected])}
          onPasteOptions={changePasteOptions}
          onRemove={() => void removeSelected()}
          onDelete={() => void deleteSelected()}
          onRestoreOriginal={() => void restoreOriginals([...selected])}
          arrange={arrange}
          onSetCover={filters.series ? () => void seriesActions.setCover() : undefined}
          onArtistCover={nameTags ? (path) => void setArtistCover(path) : undefined}
          join={join}
          onSplit={filters.series && series ? () => void seriesActions.splitSeries() : undefined}
          order={
            filters.series && fullyLoaded
              ? { of: "Serie", can: seriesActions.canMove, onMove: seriesActions.moveSelected }
              : album
                ? {
                    of: "Album",
                    can: albumActions.reorder.canMove,
                    onMove: albumActions.reorder.moveSelected,
                    blocked: albumOrder ? undefined : "Nur in der Sortierung „Reihenfolge des Albums“",
                  }
                : undefined
          }
          onTakeFromAlbum={album ? () => void albumActions.takeOut() : undefined}
          wholeStacks={
            filters.stackSeries && !filters.similarTo && filters.series === null && filters.album === null && selectedImages.some((img) => img.series)
              ? {
                  on: wholeStacks,
                  images: selectedImages.reduce((sum, img) => sum + (img.series ? img.series.size - 1 : 0), selectedImages.length),
                  onChange: setWholeStacks,
                }
              : undefined
          }
          onSuggestTags={onSimilarContent ? () => setDialog({ kind: "review", ids: [...selected] }) : undefined}
          onDescribe={captioner && captions?.available ? () => setDialog({ kind: "caption", ids: [...selected] }) : undefined}
          onJoinGifs={gifJoinEnabled && gifJoin ? () => setDialog({ kind: "gifJoin", ids: [...selected] }) : undefined}
          onImageVideo={imageVideo ? () => void onSelection(async (ids) => setDialog({ kind: "imageVideo", ids })) : undefined}
          onZipExport={() => {
            const upscaled = selectedImages.filter((img) => img.original).length;
            void onSelection(async (ids) => setDialog({ kind: "zip", ids, upscaled }));
          }}
          onConvertPsd={() => setDialog({ kind: "convert", images: selectedImages.filter((img) => /\.psd$/i.test(img.filename)) })}
          onRepair={() => setDialog({ kind: "repair", images: selectedImages.filter((img) => img.file_damage === "truncated") })}
          onRenameFiles={() => void onSelection(async (ids) => setDialog({ kind: "rename", ids }))}
          onSetLocation={gps ? setLocation : undefined}
          filesMenuRequest={filesMenuRequest}
        />
      )}
      {menuAt && selected.size > 0 && (
        <SelectionMenu
          x={menuAt.x}
          y={menuAt.y}
          selected={selectedImages}
          ids={selectedIds}
          busy={busy}
          arrange={arrange}
          join={join}
          upscaleOptions={upscaleOptions}
          onUpscaleStarted={onUpscaleStarted}
          onVideoUpscale={() => setFilesMenuRequest((n) => n + 1)}
          onRemove={() => void removeSelected()}
          onSetLocation={gps ? setLocation : undefined}
          onClose={closeMenu}
        />
      )}
      <Suspense fallback={null}>
        {dialog?.kind === "fields" && (
          <MetadataDialog
            images={images.filter((img) => dialog.ids.includes(img.id))}
            busy={busy}
            onSave={(change) => void editImages(dialog.ids, change).then((ok) => ok && closeDialog())}
            onClose={closeDialog}
          />
        )}
        {dialog?.kind === "album" && (
          <AlbumDialog
            count={dialog.ids.length}
            albums={(collections.list ?? []).filter((c) => c.kind === "album")}
            onAdd={(target) => albumActions.addTo(target, dialog.ids)}
            onCreate={(name) => albumActions.addToNew(name, dialog.ids)}
            onClose={closeDialog}
          />
        )}
        {dialog?.kind === "review" && (
          <TagReviewDialog
            ids={dialog.ids}
            onClose={(done) => {
              closeDialog();
              if (!done) return;
              applyResult(done.result);
              setNotice(done.summary);
            }}
          />
        )}
        {dialog?.kind === "caption" && captions && (
          <CaptionDialog
            ids={dialog.ids}
            status={captions}
            onClose={(job) => {
              closeDialog();
              if (job) setCaptionJob(job);
            }}
          />
        )}
        {dialog?.kind === "rename" && <RenameSelection imageIds={dialog.ids} onRenamed={onConverted} onClose={closeDialog} />}
        {dialog?.kind === "location" && (
          <LocationDialog
            ids={dialog.ids}
            images={dialog.images}
            onDone={(ids, removed) => {
              refreshImages(ids);
              setNotice(`Ort ${removed ? "gelöscht" : "gesetzt"}: ${plural(ids.length, "Bild", "Bilder")}.`);
            }}
            onClose={closeDialog}
          />
        )}
        {dialog?.kind === "convert" && <ConvertDialog images={dialog.images} onConverted={onConverted} onClose={closeDialog} />}
        {dialog?.kind === "repair" && <RepairDialog images={dialog.images} onRepaired={onConverted} onClose={closeDialog} />}
        {dialog?.kind === "gifJoin" && <GifJoinDialog ids={dialog.ids} onClose={onFileMade} />}
        {dialog?.kind === "zip" && (
          <ZipExportDialog target={{ image_ids: dialog.ids }} upscaled={dialog.upscaled} onClose={closeDialog} />
        )}
        {dialog?.kind === "imageVideo" && (
          <ImageVideoDialog ids={dialog.ids} scope={`${dialog.ids.length} ausgewählten Bildern`} onClose={onFileMade} />
        )}
        {dialog?.kind === "compare" && (
          <CompareView
            images={dialog.ids.map((id) => images.find((img) => img.id === id)).filter((img) => img !== undefined)}
            onEdit={(ids, change) => void editImages(ids, change)}
            onClose={closeDialog}
          />
        )}
      </Suspense>
      {lightbox !== null && !slideshow.filming && (
        <Lightbox items={items} index={lightbox} onIndex={setLightbox} onClose={() => setLightbox(null)} />
      )}
    </>
  );
}
