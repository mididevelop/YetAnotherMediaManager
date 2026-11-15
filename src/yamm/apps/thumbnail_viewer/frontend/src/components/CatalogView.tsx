import { formatClock, formatDimensions, Lightbox, type LightboxItem } from "@yamm/ui";
import { memo, useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { captionApi, catalogApi, catalogDisplayUrl, catalogThumbnailUrl, gifJoinApi, seriesApi } from "../api";
import { confirmDelete, describeFiles } from "../deletion";
import { gridColumns } from "../grid";
import { useGridKeys } from "../hooks/useGridKeys";
import { useMetadataClipboard } from "../hooks/useMetadataClipboard";
import { useStableActions } from "../hooks/useStableActions";
import { editForKey, isTyping } from "../keys";
import type {
  CaptionJob,
  CaptionStatus,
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
import { CatalogTile } from "./CatalogTile";
import { CompareView } from "./CompareView";
import { describeCopied } from "./CopyPasteControls";
import { PlaybackFallback } from "./PlaybackFallback";
import { ImageInfoPanel } from "./ImageInfoPanel";
import { MetadataDialog } from "./MetadataDialog";
import { SelectionBar } from "./SelectionBar";
import { LoadMore } from "./LoadMore";
import { SimilarBanner } from "./SimilarBanner";
import { ContentBanner } from "./ContentBanner";
import { moveBlock, moveTarget } from "../series";
import { SeriesBanner } from "./SeriesBanner";
import { confirmDialog, promptDialog } from "./Dialogs";
import { TagReviewDialog } from "./TagReviewDialog";
import { CaptionDialog } from "./CaptionDialog";
import { GifJoinDialog } from "./GifJoinDialog";
import { ConvertDialog } from "./ConvertDialog";
import { CaptionBanner } from "./CaptionBanner";

const PAGE_SIZE = 120;

/** What a tile of the grid can do (one stable object for all tiles). */
interface TileActions {
  hover: (index: number) => void;
  select: (index: number, event: MouseEvent) => void;
  open: (index: number) => void;
  tag: (path: string) => void;
  rate: (image: CatalogImage, rating: number) => void;
  reject: (image: CatalogImage) => void;
  removeTag: (image: CatalogImage, path: string) => void;
  openSeries: (image: CatalogImage) => void;
  dragStart: (image: CatalogImage) => void;
  dropOn: (image: CatalogImage) => void;
}

interface GridTileProps {
  image: CatalogImage;
  index: number;
  size: number;
  selected: boolean;
  current: boolean;
  seriesView: boolean;
  stacked: boolean;
  actions: TileActions;
}

/**
 * A tile of the grid that re-renders only when its own props change: hovering or
 * selecting one tile must not render the thousands of others loaded.
 */
const GridTile = memo(function GridTile({ image, index, actions, ...props }: GridTileProps) {
  return (
    <CatalogTile
      image={image}
      {...props}
      onHover={() => actions.hover(index)}
      onSelect={(e) => actions.select(index, e)}
      onOpen={() => actions.open(index)}
      onTag={actions.tag}
      onRate={(rating) => actions.rate(image, rating)}
      onReject={() => actions.reject(image)}
      onRemoveTag={(path) => actions.removeTag(image, path)}
      onOpenSeries={() => actions.openSeries(image)}
      onDragStart={() => actions.dragStart(image)}
      onDropOn={() => actions.dropOn(image)}
    />
  );
});

interface Props {
  filters: Filters;
  tileSize: number;
  /** Changes after a sync to force a reload. */
  reloadKey: number;
  tags: Tag[];
  onTag: (path: string) => void;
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
}

const dateTime = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium", timeStyle: "medium" });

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
}: Props) {
  const [images, setImages] = useState<CatalogImage[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lightbox, setLightbox] = useState<number | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  // size of the selection made with "alle gefilterten" (export then uses the filter)
  const [filterSelection, setFilterSelection] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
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
  // the captioner (null: not asked yet), the images of its dialog and its latest run
  const [captions, setCaptions] = useState<CaptionStatus | null>(null);
  const [captionIds, setCaptionIds] = useState<number[] | null>(null);
  const [captionJob, setCaptionJob] = useState<CaptionJob | null>(null);
  // GIF snippets being joined
  const [gifJoinIds, setGifJoinIds] = useState<number[] | null>(null);
  const [convertImages, setConvertImages] = useState<CatalogImage[] | null>(null);
  // experimental, off unless `<GifJoin> Enabled`
  const [gifJoinEnabled, setGifJoinEnabled] = useState(false);

  async function load(offset: number) {
    const id = ++requestId.current;
    setLoading(true);
    setError(null);
    try {
      if (filters.similarTo) {
        const page = await catalogApi.similar(filters.similarTo.id, filters.maxDistance);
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
      const [page, opened] = await Promise.all([
        catalogApi.images(filters, offset, PAGE_SIZE),
        filters.series && offset === 0 ? seriesApi.get(filters.series.id).catch(() => null) : Promise.resolve(undefined),
      ]);
      if (id !== requestId.current) return; // a newer filter state won the race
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

  // whether images can be described, and a run still going (e.g. after a reload)
  useEffect(() => {
    captionApi
      .status()
      .then(setCaptions)
      .catch(() => undefined);
    captionApi
      .jobs()
      .then((jobs) => {
        const running = jobs.find((j) => j.status === "queued" || j.status === "running");
        if (running) setCaptionJob((current) => current ?? running);
      })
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

  const onConverted = useCallback(
    (ids: number[]) => {
      refreshImages(ids);
      onCatalogChanged();
    },
    // refreshImages only uses state setters
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [onCatalogChanged],
  );

  async function restoreOriginals(ids: number[]) {
    const upscaled = images.filter((img) => ids.includes(img.id) && img.original);
    if (!upscaled.length) return;
    const question =
      upscaled.length === 1
        ? `Original von „${upscaled[0].filename}“ wiederherstellen?`
        : `Originale von ${upscaled.length} Bildern wiederherstellen?`;
    const ok = await confirmDialog(`${question}\n\nDie hochskalierten Dateien werden in den Papierkorb-Ordner verschoben.`, {
      title: "Original wiederherstellen",
      confirmLabel: "Wiederherstellen",
    });
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      const result = await catalogApi.restoreOriginal(upscaled.map((img) => img.id));
      const failed = Object.entries(result.failed);
      setNotice(`${result.restored} Original${result.restored === 1 ? "" : "e"} wiederhergestellt.`);
      if (failed.length) setError(`Nicht wiederhergestellt: ${failed.map(([p, e]) => `${p}: ${e}`).join("; ")}`);
      refreshImages(upscaled.map((img) => img.id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Change metadata of `ids` and update the loaded images in place; false on an error. */
  async function editImages(ids: number[], change: ImageEdit): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      const changed = await catalogApi.editImages(ids, change);
      setImages((current) => current.map((img) => (changed[img.id] ? { ...img, ...changed[img.id] } : img)));
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  // darktable-like keys in the lightbox: 0-5 stars, R reject, F1-F5 color labels
  useEffect(() => {
    if (lightbox === null) return;
    const image = images[lightbox];
    if (!image) return;
    function onKey(event: KeyboardEvent) {
      if (isTyping(event)) return;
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
  }, [lightbox, images]);

  function copyFrom(image: CatalogImage) {
    const snapshot: MetadataClipboard = copy(image);
    setNotice(`Metadaten von ${image.filename} kopiert: ${describeCopied(snapshot)}`);
  }

  async function pasteTo(ids: number[]) {
    if (!copied || !ids.length) return;
    setBusy(true);
    setError(null);
    try {
      const result = await catalogApi.paste(ids, copied, pasteOptions);
      setImages((current) =>
        current.map((img) => (result.images[String(img.id)] ? { ...img, ...result.images[String(img.id)] } : img)),
      );
      onTagsChanged(result.tags);
      setNotice(`Metadaten von ${copied.filename} auf ${ids.length} Bild(er) übertragen.`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  useGridKeys({
    enabled: lightbox === null && compareIds === null && fieldIds === null && reviewIds === null && captionIds === null,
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
    setBusy(true);
    setError(null);
    try {
      const ids = await catalogApi.imageIds(filters);
      setSelected(new Set(ids));
      setFilterSelection(ids.length);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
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
  async function tagging(ids: number[], add: string[], remove: number[]): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      applyResult(await catalogApi.tagging(ids, add, remove));
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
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

  /** Run `run` with the selected ids, stacks expanded to all their images. */
  async function onSelection(run: (ids: number[]) => Promise<unknown>) {
    try {
      await run(await wholeIds([...selected]));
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

  async function removeSelected() {
    const ids = await selectionIds();
    if (!ids) return;
    const stacks = ids.length > selected.size ? ` (${selected.size} ausgewählt, dazu alle Bilder ihrer Serien)` : "";
    const ok = await confirmDialog(
      `${ids.length} Bild(er)${stacks} aus dem Katalog entfernen?\n\nDie Dateien und ihre JSON-/XMP-Dateien bleiben ` +
        "erhalten. Ein späterer Ordnerimport nimmt sie wieder auf, der Darktable-Import nicht.",
      { title: "Aus dem Katalog entfernen", confirmLabel: "Entfernen", danger: true },
    );
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      const result = await catalogApi.removeImages(ids);
      setNotice(`${result.removed} Bild(er) aus dem Katalog entfernt.`);
      dropImages(new Set(ids));
      if (ids.length > selected.size) void load(0); // stacks: the pages change
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function deleteSelected() {
    const ids = await selectionIds();
    if (!ids) return;
    const stacked = ids.length > selected.size;
    setBusy(true);
    setError(null);
    try {
      const choice = await confirmDelete(ids);
      if (!choice) return;
      const result = await catalogApi.deleteImages(ids, choice.withOriginals);
      const failed = Object.entries(result.failed);
      const failedPaths = new Set(failed.map(([path]) => path));
      setNotice(`Gelöscht – nach ${result.trash_dir} verschoben: ${describeFiles(Object.keys(result.moved))}.`);
      if (failed.length) setError(`Nicht gelöscht: ${failed.map(([p, e]) => `${p}: ${e}`).join("; ")}`);
      // every catalog row of a deleted file goes (all Darktable versions)
      const deletedPaths = new Set(
        images.filter((img) => ids.includes(img.id) && !failedPaths.has(img.path)).map((img) => img.path),
      );
      dropImages(new Set(images.filter((img) => deletedPaths.has(img.path)).map((img) => img.id)));
      if (stacked) void load(0); // stacks: the pages change
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Run a series change, show `done(result)` and load the stacks anew. */
  async function changeSeries<T>(action: () => Promise<T>, done: (result: T) => string) {
    setBusy(true);
    setError(null);
    try {
      const result = await action();
      setNotice(done(result));
      // the stacks change: load the pages anew (the notice stays)
      setSelected(new Set());
      setCursor(null);
      void load(0);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function makeSeries() {
    const ids = [...selected];
    const first = selectedImages
      .map((img) => img.taken_at)
      .filter((t) => t !== null)
      .sort()[0];
    const name = await promptDialog(`${ids.length} Bilder als Serie zusammenfassen. Name der Serie:`, {
      title: "Als Serie",
      defaultValue: `Serie · ${first ? dateTime.format(new Date(first)) : ids.length + " Bilder"}`,
      confirmLabel: "Serie anlegen",
    });
    if (!name) return;
    await changeSeries(
      () => seriesApi.create(ids, name),
      (created) => `Serie „${created.name}“ mit ${created.size} Bildern angelegt.`,
    );
  }

  async function leaveSeries() {
    const ids = [...selected];
    await changeSeries(
      () => seriesApi.leave(ids),
      (result) => `${result.count} Bild(er) aus ihrer Serie gelöst.`,
    );
  }

  async function setCover() {
    const image = selectedImages[0];
    if (!image?.series) return;
    await changeSeries(
      () => seriesApi.change(image.series!.id, { cover_id: image.id }),
      () => `${image.filename} ist jetzt das Titelbild.`,
    );
  }

  async function renameSeries() {
    if (!series) return;
    const name = await promptDialog("Neuer Name der Serie:", {
      title: "Serie umbenennen",
      defaultValue: series.name,
      confirmLabel: "Umbenennen",
    });
    if (!name || name === series.name) return;
    const ok = await changeSeries(
      () => seriesApi.change(series.id, { name }),
      (changed) => `Serie heißt jetzt „${changed.name}“.`,
    );
    if (ok) onOpenSeries({ id: series.id, name });
  }

  async function dissolveSeries() {
    if (!series) return;
    const ok = await confirmDialog(`Serie „${series.name}“ auflösen?\n\nDie ${series.size} Bilder bleiben im Katalog.`, {
      title: "Serie auflösen",
      confirmLabel: "Auflösen",
      danger: true,
    });
    if (!ok) return;
    if (await changeSeries(() => seriesApi.dissolve(series.id), () => `Serie „${series.name}“ aufgelöst.`)) {
      onCloseSeries();
    }
  }

  const selectedImages = useMemo(() => images.filter((img) => selected.has(img.id)), [images, selected]);

  /**
   * What "zur Serie hinzufügen" does with the selection: the series of the first selected
   * image receives the other selected images; whole stacks (series) are merged into it.
   */
  const joinPlan = useMemo(() => {
    if (selected.size !== selectedImages.length || filters.series !== null) return null;
    const target = selectedImages.find((img) => img.series)?.series;
    if (!target) return null;
    const mergeIds: number[] = [];
    const imageIds: number[] = [];
    for (const img of selectedImages) {
      if (img.series?.id === target.id) continue;
      if (img.series && stackActive) {
        if (!mergeIds.includes(img.series.id)) mergeIds.push(img.series.id);
      } else {
        imageIds.push(img.id);
      }
    }
    return mergeIds.length + imageIds.length === 0 ? null : { target, mergeIds, imageIds };
  }, [selected.size, selectedImages, filters.series, stackActive]);

  async function joinSeries() {
    if (!joinPlan) return;
    const { target, mergeIds, imageIds } = joinPlan;
    await changeSeries(
      () => seriesApi.add(target.id, { imageIds, mergeIds }),
      (info) => `Serie „${info.name}“ hat jetzt ${info.size} Bilder.`,
    );
  }

  async function splitSeries() {
    const image = selectedImages[0];
    if (!series || !image) return;
    const name = await promptDialog(
      `Die Serie „${series.name}“ ab ${image.filename} teilen: dieses Bild und alle folgenden bilden eine neue Serie. Name der neuen Serie:`,
      { title: "Serie teilen", defaultValue: `${series.name} (2)`, confirmLabel: "Teilen" },
    );
    if (!name) return;
    await changeSeries(
      () => seriesApi.split(series.id, image.id, name),
      (created) => `Neue Serie „${created.name}“ mit ${created.size} Bildern abgetrennt.`,
    );
  }

  /** Move `ids` of the opened series before `beforeId` (`null`: to the end), keeping the selection. */
  async function moveInSeries(ids: Set<number>, beforeId: number | null) {
    if (!series) return;
    setBusy(true);
    setError(null);
    try {
      await seriesApi.move(series.id, [...ids], beforeId);
      if (images.length === total) {
        setImages((current) => moveBlock(current, ids, beforeId));
      } else {
        void load(0);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** The images are loaded completely (their order can be changed here). */
  const fullyLoaded = total !== null && images.length === total;

  function moveSelected(way: "first" | "left" | "right" | "last") {
    const before = moveTarget(images, selected, way);
    if (before === undefined || (way === "right" && before === null && !fullyLoaded)) return;
    void moveInSeries(selected, before);
  }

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

  const baseItems: LightboxItem[] = useMemo(
    () =>
      images.map((img) => ({
        key: String(img.id),
        src: catalogDisplayUrl(img.id, img.filename),
        video: img.media_type === "video",
        pdf: img.media_type === "pdf",
        poster: img.media_type === "video" ? catalogThumbnailUrl(img.id, 512, img.filename) : undefined,
        unplayable: img.media_type === "video" ? <PlaybackFallback image={img} /> : undefined,
        title: img.path,
        details: `${formatDimensions(img.width, img.height)}${img.duration != null ? ` · ${formatClock(img.duration)}` : ""}`,
        keys: "0–5 Sterne · R ablehnen · F1–F5 Farben",
        links: img.upscales.map((u) => ({
          label: `⤢ ${u.scale}× ${u.name}`,
          href: u.url,
          title: `Hochskaliert mit ${u.model} – in neuem Tab öffnen`,
        })),
      })),
    [images],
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
                    onRestoreOriginal={(image) => void restoreOriginals([image.id])}
                  />
                ),
              }
            : item,
        )
      : baseItems;

  return (
    <>
      <p className="mb-3 text-sm text-neutral-400">
        {total === null ? "lädt …" : `${total.toLocaleString("de-DE")} Bilder`}
        {total !== null && images.length < total && ` · ${images.length} geladen`}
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
      {notice && (
        <p className="mb-3 flex items-center gap-3 rounded-lg border border-emerald-900 bg-emerald-950/40 px-4 py-2 text-sm text-emerald-200" role="status">
          {notice}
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
          onRename={() => void renameSeries()}
          onDissolve={() => void dissolveSeries()}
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
          onMakeSeries={() => void makeSeries()}
          onLeaveSeries={() => void leaveSeries()}
          onSetCover={filters.series ? () => void setCover() : undefined}
          join={joinPlan ? { name: joinPlan.target.name, merged: joinPlan.mergeIds.length, onJoin: () => void joinSeries() } : undefined}
          onSplit={filters.series && series ? () => void splitSeries() : undefined}
          order={
            filters.series && fullyLoaded
              ? {
                  can: (way) => {
                    const before = moveTarget(images, selected, way);
                    return before !== undefined && !(way === "right" && before === null && !fullyLoaded);
                  },
                  onMove: moveSelected,
                }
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
          onJoinGifs={gifJoinEnabled ? () => setGifJoinIds([...selected]) : undefined}
          onConvertPsd={() => setConvertImages(selectedImages.filter((img) => /\.psd$/i.test(img.filename)))}
        />
      )}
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
      {compareIds !== null && (
        <CompareView
          images={compareIds.map((id) => images.find((img) => img.id === id)).filter((img) => img !== undefined)}
          onEdit={(ids, change) => void editImages(ids, change)}
          onClose={() => setCompareIds(null)}
        />
      )}
      {lightbox !== null && (
        <Lightbox items={items} index={lightbox} onIndex={setLightbox} onClose={() => setLightbox(null)} />
      )}
    </>
  );
}
