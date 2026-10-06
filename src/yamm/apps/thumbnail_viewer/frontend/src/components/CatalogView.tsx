import { formatDimensions, Lightbox, type LightboxItem } from "@yamm/ui";
import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { catalogApi, catalogFileUrl, catalogThumbnailUrl, duplicateScanUrl, upscaleApi } from "../api";
import {
  DEFAULT_PASTE,
  type AppLink,
  type CatalogImage,
  type MetadataClipboard,
  type PasteOptions,
  type Filters,
  type ImageEdit,
  type Tag,
  type TaggingResult,
  type UpscaleJob,
  type UpscaleOptions,
} from "../types";
import { editForKey, gridColumns, isTyping } from "../keys";
import { CatalogTile } from "./CatalogTile";
import { CompareView } from "./CompareView";
import { CopyPasteControls, describeCopied } from "./CopyPasteControls";
import { MetadataDialog } from "./MetadataDialog";
import { cameraLine } from "../camera";
import { loadValue, save } from "../storage";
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
  /** Show the images visually similar to `image`. */
  onSimilar: (image: CatalogImage) => void;
  /** The duplicate viewer (for the "not analysed yet" hint). */
  duplicateViewer: AppLink | null;
  /** Images were removed or deleted: folder/tag counts and stats changed. */
  onCatalogChanged: () => void;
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
  duplicateViewer,
  onCatalogChanged,
}: Props) {
  const [images, setImages] = useState<CatalogImage[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lightbox, setLightbox] = useState<number | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  // keyboard cursor of the grid (also follows the mouse, like Darktable's hover)
  const [cursor, setCursor] = useState<number | null>(null);
  const [compareIds, setCompareIds] = useState<number[] | null>(null);
  // images whose descriptive fields are being edited
  const [fieldIds, setFieldIds] = useState<number[] | null>(null);
  const gridRef = useRef<HTMLUListElement>(null);
  // copied metadata survives filter and tab changes (per browser)
  const [copied, setCopied] = useState<MetadataClipboard | null>(() =>
    loadValue<MetadataClipboard | null>("yamm.thumbnails.clipboard", null),
  );
  const [pasteOptions, setPasteOptions] = useState<PasteOptions>(() =>
    ({ ...DEFAULT_PASTE, ...loadValue<Partial<PasteOptions>>("yamm.thumbnails.paste", {}) }),
  );
  // source of the similarity view; `indexed` false: no embedding stored yet
  const [similar, setSimilar] = useState<{ source: CatalogImage; indexed: boolean } | null>(null);
  const lastClicked = useRef<number | null>(null);
  const requestId = useRef(0);

  async function load(offset: number) {
    const id = ++requestId.current;
    setLoading(true);
    setError(null);
    try {
      if (filters.similarTo) {
        const page = await catalogApi.similar(filters.similarTo.id, filters.maxDistance);
        if (id !== requestId.current) return;
        setSimilar({ source: page.source, indexed: page.indexed });
        setTotal(page.images.length);
        setImages(page.images);
        return;
      }
      const page = await catalogApi.images(filters, offset, PAGE_SIZE);
      if (id !== requestId.current) return; // a newer filter state won the race
      setSimilar(null);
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
    setNotice(null);
    setCursor(null);
    setCompareIds(null);
    setFieldIds(null);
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
    const snapshot: MetadataClipboard = {
      sourceId: image.id,
      filename: image.filename,
      rating: image.rating,
      rejected: image.rejected,
      color_labels: image.color_labels,
      tags: image.tags,
      texts: {
        title: image.title,
        description: image.description,
        creator: image.creator,
        publisher: image.publisher,
        rights: image.rights,
        notes: image.notes,
      },
    };
    setCopied(snapshot);
    save("yamm.thumbnails.clipboard", snapshot);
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

  function changePasteOptions(options: PasteOptions) {
    setPasteOptions(options);
    save("yamm.thumbnails.paste", options);
  }

  // lighttable keys in the grid: arrows move the cursor (Shift extends the selection),
  // Space toggles, Ctrl+A selects all loaded, Enter opens, Esc clears the selection;
  // 0–5 / R / F1–F5 act on the selection, or on the image under the cursor
  useEffect(() => {
    if (lightbox !== null || compareIds !== null || fieldIds !== null) return;
    function move(to: number, extend: boolean) {
      const index = Math.max(0, Math.min(images.length - 1, to));
      if (extend) {
        setSelected((current) => {
          const next = new Set(current);
          if (cursor !== null) next.add(images[cursor].id);
          next.add(images[index].id);
          return next;
        });
      }
      setCursor(index);
      gridRef.current?.children[index]?.scrollIntoView({ block: "nearest" });
    }
    function onKey(event: KeyboardEvent) {
      if (isTyping(event) || !images.length) return;
      const columns = gridColumns(gridRef.current);
      const at = cursor ?? -1;
      const steps: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns };
      const targets = selected.size
        ? images.filter((img) => selected.has(img.id))
        : cursor !== null
          ? [images[cursor]]
          : [];
      const ctrl = event.ctrlKey || event.metaKey;
      if (ctrl && event.key.toLowerCase() === "c" && targets.length === 1) {
        event.preventDefault();
        copyFrom(targets[0]);
      } else if (ctrl && event.key.toLowerCase() === "v" && copied && targets.length) {
        event.preventDefault();
        void pasteTo(targets.map((img) => img.id));
      } else if (ctrl && event.key.toLowerCase() === "a") {
        event.preventDefault();
        setSelected(new Set(images.map((img) => img.id)));
      } else if (event.key in steps && !event.ctrlKey && !event.altKey) {
        event.preventDefault();
        move(at < 0 ? 0 : at + steps[event.key], event.shiftKey);
      } else if (event.key === " " && cursor !== null) {
        event.preventDefault();
        const id = images[cursor].id;
        setSelected((current) => {
          const next = new Set(current);
          if (next.has(id)) next.delete(id);
          else next.add(id);
          return next;
        });
      } else if (event.key === "Enter" && cursor !== null) {
        setLightbox(cursor);
      } else if (event.key === "Escape") {
        setSelected(new Set());
      } else {
        const edit = editForKey(event, targets);
        if (edit) {
          event.preventDefault();
          void editImages(targets.map((img) => img.id), edit);
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // editImages only uses setters and the api
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lightbox, compareIds, fieldIds, images, cursor, selected, copied, pasteOptions]);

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

  /** Drop `gone` from the loaded images and the selection. */
  function dropImages(gone: Set<number>) {
    setImages((current) => current.filter((img) => !gone.has(img.id)));
    setTotal((t) => (t === null ? t : t - gone.size));
    setSelected(new Set());
    onCatalogChanged();
  }

  async function removeSelected() {
    const ids = [...selected];
    const ok = window.confirm(
      `${ids.length} Bild(er) aus dem Katalog entfernen?\n\nDie Dateien und ihre JSON-/XMP-Dateien bleiben ` +
        "erhalten. Ein späterer Ordnerimport nimmt sie wieder auf, der Darktable-Import nicht.",
    );
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      const result = await catalogApi.removeImages(ids);
      setNotice(`${result.removed} Bild(er) aus dem Katalog entfernt.`);
      dropImages(new Set(ids));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function deleteSelected() {
    const ids = [...selected];
    const ok = window.confirm(
      `${ids.length} Bild(er) löschen?\n\nDie Dateien werden mit ihren JSON- und XMP-Dateien in den ` +
        "Papierkorb-Ordner verschoben und aus dem Katalog entfernt.",
    );
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      const result = await catalogApi.deleteImages(ids);
      const failed = Object.entries(result.failed);
      const failedPaths = new Set(failed.map(([path]) => path));
      setNotice(
        `${result.images} Bild(er) gelöscht – ${Object.keys(result.moved).length} Datei(en) nach ` +
          `${result.trash_dir} verschoben.`,
      );
      if (failed.length) setError(`Nicht gelöscht: ${failed.map(([p, e]) => `${p}: ${e}`).join("; ")}`);
      // every catalog row of a deleted file goes (all Darktable versions)
      const deletedPaths = new Set(
        images.filter((img) => ids.includes(img.id) && !failedPaths.has(img.path)).map((img) => img.path),
      );
      dropImages(new Set(images.filter((img) => deletedPaths.has(img.path)).map((img) => img.id)));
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
        panel: (
          <div className="flex flex-col gap-3">
            <div className="mx-auto flex w-full max-w-5xl flex-col gap-2 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => onSimilar(img)}
                  className="rounded-md border border-emerald-800 px-2 py-0.5 text-xs text-emerald-200 hover:bg-emerald-900/50"
                >
                  ≈ Ähnliche Bilder
                </button>
                <button
                  type="button"
                  onClick={() => setFieldIds([img.id])}
                  className="rounded-md border border-neutral-700 px-2 py-0.5 text-xs text-neutral-200 hover:bg-neutral-800"
                >
                  ✎ Felder bearbeiten
                </button>
                {cameraLine(img) && (
                  <span className="text-xs text-neutral-400" aria-label="Aufnahmedaten">
                    📷 {cameraLine(img)}
                  </span>
                )}
              </div>
              {img.title && <p className="font-medium text-neutral-100">{img.title}</p>}
              {img.description && <p className="whitespace-pre-wrap text-neutral-300">{img.description}</p>}
              {(img.creator || img.publisher || img.rights || img.notes) && (
                <p className="flex flex-wrap gap-x-4 text-xs text-neutral-400">
                  {img.creator && <span>Urheber: {img.creator}</span>}
                  {img.publisher && <span>Herausgeber: {img.publisher}</span>}
                  {img.rights && <span>Rechte: {img.rights}</span>}
                  {img.notes && <span>Notizen: {img.notes}</span>}
                </p>
              )}
            </div>
            {img.prompt_id && <PromptPanel promptId={img.prompt_id} onShowImages={onShowPromptImages} />}
          </div>
        ),
      })),
    [images, onShowPromptImages, onSimilar],
  );

  return (
    <>
      <p className="mb-3 text-sm text-neutral-400">
        {total === null ? "lädt …" : `${total.toLocaleString("de-DE")} Bilder`}
        {total !== null && images.length < total && ` · ${images.length} geladen`}
        {images.length > 0 && selected.size === 0 && (
          <span
            className="text-neutral-600"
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
      {similar && (
        <div
          className="mb-4 flex items-center gap-3 rounded-lg border border-emerald-900 bg-emerald-950/30 p-3 text-sm text-neutral-200"
          role="status"
        >
          <img src={catalogThumbnailUrl(similar.source.id)} alt="" className="size-16 shrink-0 rounded bg-neutral-800 object-cover" />
          {similar.indexed ? (
            <span>
              Ähnlich zu <strong>{similar.source.filename}</strong>, ähnlichste zuerst. Die übrigen Filter gelten
              hier nicht; die Schwelle stellt der Regler in der Filterleiste ein.
            </span>
          ) : (
            <span>
              <strong>{similar.source.filename}</strong> wurde noch nicht analysiert – ähnliche Bilder findet erst ein
              Duplikat-Scan seines Ordners.{" "}
              {duplicateViewer && (
                <a
                  href={duplicateScanUrl(duplicateViewer, similar.source.folder)}
                  target="_blank"
                  rel="noreferrer"
                  className="text-sky-400 hover:text-sky-300"
                >
                  Im Duplicate Viewer scannen ↗
                </a>
              )}
            </span>
          )}
        </div>
      )}
      {total === 0 && (!similar || similar.indexed) && (
        <p className="py-16 text-center text-neutral-500">
          {similar ? "Keine ähnlichen Bilder – Schwelle in der Filterleiste lockern." : "Keine Bilder für diese Filter."}
        </p>
      )}
      <ul className="grid gap-3" style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${tileSize}px, 1fr))` }}>
        {images.map((image, i) => (
          <li key={image.id}>
            <CatalogTile
              image={image}
              size={tileSize}
              selected={selected.has(image.id)}
              current={cursor === i}
              onHover={() => setCursor(i)}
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
              <button
                type="button"
                disabled={selectedImages.length < 2 || selectedImages.length > 4}
                onClick={() => setCompareIds(selectedImages.map((img) => img.id))}
                title="2 bis 4 ausgewählte Bilder nebeneinander vergleichen"
                className="rounded-md border border-amber-800 px-2.5 py-1 text-xs text-amber-200 hover:bg-amber-900/40 disabled:border-neutral-800 disabled:text-neutral-600"
              >
                ⧉ Vergleichen
              </button>
              {selectedImages.length === 1 && (
                <button
                  type="button"
                  onClick={() => onSimilar(selectedImages[0])}
                  className="rounded-md border border-emerald-800 px-2.5 py-1 text-xs text-emerald-200 hover:bg-emerald-900/50"
                >
                  ≈ Ähnliche
                </button>
              )}
              <UpscaleControls imageIds={[...selected]} options={upscaleOptions} onStarted={onUpscaleStarted} />
              <ExportMenu target={{ image_ids: [...selected] }} scope={`${selected.size} ausgewählte Bilder`} compact dropUp />
            </>
          }
          trailing={
            <>
              <button
                type="button"
                onClick={() => setFieldIds([...selected])}
                title="Titel, Beschreibung, Urheber, Herausgeber, Rechte und Notizen bearbeiten"
                className="rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-200 hover:bg-neutral-800"
              >
                ✎ Felder
              </button>
              <CopyPasteControls
                canCopy={selectedImages.length === 1}
                copied={copied}
                options={pasteOptions}
                busy={busy}
                onCopy={() => copyFrom(selectedImages[0])}
                onPaste={() => void pasteTo([...selected])}
                onOptions={changePasteOptions}
              />
              <button
                type="button"
                disabled={busy}
                onClick={() => void removeSelected()}
                title="Aus dem Katalog entfernen, Dateien bleiben"
                className="rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-300 hover:bg-neutral-800 disabled:opacity-50"
              >
                Entfernen
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void deleteSelected()}
                title="Dateien samt JSON/XMP in den Papierkorb-Ordner verschieben"
                className="rounded-md border border-red-800 px-2.5 py-1 text-xs text-red-200 hover:bg-red-900/50 disabled:opacity-50"
              >
                🗑 Löschen
              </button>
            </>
          }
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
