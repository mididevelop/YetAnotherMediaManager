import { formatDimensions, Lightbox, type LightboxItem } from "@yamm/ui";
import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { catalogApi, catalogFileUrl, upscaleApi } from "../api";
import type {
  CatalogImage,
  Filters,
  ImageEdit,
  Tag,
  TaggingResult,
  UpscaleJob,
  UpscaleOptions,
} from "../types";
import { CatalogTile } from "./CatalogTile";
import { ExportMenu } from "./ExportMenu";
import { MetaControls } from "./MetaControls";
import { PromptPanel } from "./PromptPanel";
import { TagEditor } from "./TagEditor";
import { UpscaleControls } from "./UpscaleControls";

const PAGE_SIZE = 120;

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
}: Props) {
  const [images, setImages] = useState<CatalogImage[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lightbox, setLightbox] = useState<number | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const lastClicked = useRef<number | null>(null);
  const requestId = useRef(0);

  async function load(offset: number) {
    const id = ++requestId.current;
    setLoading(true);
    setError(null);
    try {
      const page = await catalogApi.images(filters, offset, PAGE_SIZE);
      if (id !== requestId.current) return; // a newer filter state won the race
      setTotal(page.total);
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
    void load(0);
    // `load` reads the current filters; re-run whenever they (or the data) change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters, reloadKey]);

  // Refresh only the upscale marks: a full reload would drop the selection.
  const imagesRef = useRef(images);
  imagesRef.current = images;
  useEffect(() => {
    const ids = imagesRef.current.map((img) => img.id);
    if (!upscaleDoneKey || !ids.length) return;
    upscaleApi
      .ofImages(ids)
      .then((byId) =>
        setImages((current) => current.map((img) => (byId[img.id] ? { ...img, upscales: byId[img.id] } : img))),
      )
      .catch((e: Error) => setError(e.message));
  }, [upscaleDoneKey]);

  /** Change rating/labels/reject of `ids` and update the loaded images in place. */
  async function editImages(ids: number[], change: ImageEdit) {
    setBusy(true);
    setError(null);
    try {
      const changed = await catalogApi.editImages(ids, change);
      setImages((current) => current.map((img) => (changed[img.id] ? { ...img, ...changed[img.id] } : img)));
    } catch (e) {
      setError((e as Error).message);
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
      if (event.target instanceof HTMLInputElement) return;
      if (/^[0-5]$/.test(event.key)) void editImages([image.id], { rating: Number(event.key) });
      else if (event.key === "r" || event.key === "R") void editImages([image.id], { rejected: !image.rejected });
      else if (/^F[1-5]$/.test(event.key)) {
        event.preventDefault();
        const label = Number(event.key.slice(1)) - 1;
        const has = image.color_labels.includes(label);
        void editImages([image.id], has ? { remove_labels: [label] } : { add_labels: [label] });
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // editImages only uses setters and the api
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lightbox, images]);

  function select(index: number, event: MouseEvent) {
    const id = images[index].id;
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

  async function tagging(ids: number[], add: string[], remove: number[]) {
    setBusy(true);
    setError(null);
    try {
      applyResult(await catalogApi.tagging(ids, add, remove));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const tagIds = useMemo(() => new Map(tags.map((t) => [t.path, t.id])), [tags]);
  const selectedImages = useMemo(() => images.filter((img) => selected.has(img.id)), [images, selected]);

  const items: LightboxItem[] = useMemo(
    () =>
      images.map((img) => ({
        key: String(img.id),
        src: catalogFileUrl(img.id),
        title: img.path,
        details: `${img.rejected ? "⊘ abgelehnt" : "★".repeat(img.rating) || "☆"} ${formatDimensions(img.width, img.height)}${img.tags.length ? " · " + img.tags.join(", ") : ""} · 0–5 / R / F1–F5`,
        links: img.upscales.map((u) => ({
          label: `⤢ ${u.scale}× ${u.name}`,
          href: u.url,
          title: `Hochskaliert mit ${u.model} – in neuem Tab öffnen`,
        })),
        panel: img.prompt_id ? (
          <PromptPanel promptId={img.prompt_id} onShowImages={onShowPromptImages} />
        ) : undefined,
      })),
    [images, onShowPromptImages],
  );

  return (
    <>
      <p className="mb-3 text-sm text-neutral-400">
        {total === null ? "lädt …" : `${total.toLocaleString("de-DE")} Bilder`}
        {total !== null && images.length < total && ` · ${images.length} geladen`}
        {images.length > 0 && selected.size === 0 && (
          <span className="text-neutral-600"> · Strg/Shift+Klick oder ☐ wählt Bilder zum Taggen aus</span>
        )}
      </p>
      {error && (
        <p className="mb-3 rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>
      )}
      {total === 0 && <p className="py-16 text-center text-neutral-500">Keine Bilder für diese Filter.</p>}
      <ul className="grid gap-3" style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${tileSize}px, 1fr))` }}>
        {images.map((image, i) => (
          <li key={image.id}>
            <CatalogTile
              image={image}
              size={tileSize}
              selected={selected.has(image.id)}
              onSelect={(e) => select(i, e)}
              onOpen={() => setLightbox(i)}
              onTag={onTag}
              onRate={(rating) => void editImages([image.id], { rating })}
              onRemoveTag={(path) => {
                const tagId = tagIds.get(path);
                if (tagId !== undefined) void tagging([image.id], [], [tagId]);
              }}
            />
          </li>
        ))}
      </ul>
      {total !== null && images.length < total && (
        <div className="flex justify-center py-6">
          <button
            type="button"
            onClick={() => void load(images.length)}
            disabled={loading}
            className="rounded-lg border border-neutral-700 px-4 py-2 text-sm hover:bg-neutral-800 disabled:opacity-50"
          >
            {loading ? "lädt …" : `Weitere ${Math.min(PAGE_SIZE, total - images.length)} laden`}
          </button>
        </div>
      )}
      {selected.size > 0 && (
        <TagEditor
          selected={selectedImages}
          tags={tags}
          busy={busy}
          onAdd={(path) => void tagging([...selected], [path], [])}
          onRemove={(tagId) => void tagging([...selected], [], [tagId])}
          onClear={() => setSelected(new Set())}
          onSelectPage={() => setSelected(new Set(images.map((img) => img.id)))}
          edit={<MetaControls selected={selectedImages} busy={busy} onEdit={(change) => void editImages([...selected], change)} />}
          actions={
            <>
              <UpscaleControls imageIds={[...selected]} options={upscaleOptions} onStarted={onUpscaleStarted} />
              <ExportMenu target={{ image_ids: [...selected] }} scope={`${selected.size} ausgewählte Bilder`} compact dropUp />
            </>
          }
        />
      )}
      {lightbox !== null && (
        <Lightbox items={items} index={lightbox} onIndex={setLightbox} onClose={() => setLightbox(null)} />
      )}
    </>
  );
}
