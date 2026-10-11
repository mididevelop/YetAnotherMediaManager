import { ID_CHUNK } from "../api";
import type {
  CatalogImage,
  ExportTarget,
  ImageEdit,
  MetadataClipboard,
  PasteOptions,
  Tag,
  UpscaleJob,
  UpscaleOptions,
} from "../types";
import { PROTECTED_HINT, useProtectedFiles } from "../catalog";
import { CopyPasteControls } from "./CopyPasteControls";
import { ExportMenu } from "./ExportMenu";
import { MetaControls } from "./MetaControls";
import { TagEditor } from "./TagEditor";
import { UpscaleControls } from "./UpscaleControls";

interface Props {
  /** the selected images that are loaded */
  selected: CatalogImage[];
  /** all selected ids (more than the loaded ones once all filtered images are selected) */
  ids: number[];
  /** number of images matching the filter */
  total: number;
  /** export target: the filter itself while exactly all filtered images are selected */
  exportTarget: ExportTarget;
  tags: Tag[];
  busy: boolean;
  upscaleOptions: UpscaleOptions | null;
  copied: MetadataClipboard | null;
  pasteOptions: PasteOptions;
  onAddTag: (path: string) => void;
  onRemoveTag: (tagId: number) => void;
  onClear: () => void;
  onSelectPage: () => void;
  onSelectAll: () => void;
  onEdit: (change: ImageEdit) => void;
  onCompare: () => void;
  onSimilar: (image: CatalogImage) => void;
  onUpscaleStarted: (job: UpscaleJob) => void;
  onEditFields: () => void;
  onCopy: (image: CatalogImage) => void;
  onPaste: () => void;
  onPasteOptions: (options: PasteOptions) => void;
  onRemove: () => void;
  onDelete: () => void;
  onRestoreOriginal: () => void;
}

/** Bottom bar for the selected catalog images: reject, rating, labels, tags and the bulk actions. */
export function SelectionBar({
  selected,
  ids,
  total,
  exportTarget,
  tags,
  busy,
  upscaleOptions,
  copied,
  pasteOptions,
  onAddTag,
  onRemoveTag,
  onClear,
  onSelectPage,
  onSelectAll,
  onEdit,
  onCompare,
  onSimilar,
  onUpscaleStarted,
  onEditFields,
  onCopy,
  onPaste,
  onPasteOptions,
  onRemove,
  onDelete,
  onRestoreOriginal,
}: Props) {
  const protectedFiles = useProtectedFiles();
  // deleting and upscaling go file by file: not for huge selections
  const tooMany = ids.length > ID_CHUNK;
  const tooManyHint = `Höchstens ${ID_CHUNK.toLocaleString("de-DE")} Bilder auf einmal`;
  const upscaled = selected.filter((img) => img.original).length;
  return (
    <TagEditor
      selected={selected}
      count={ids.length}
      total={total}
      tags={tags}
      busy={busy}
      onAdd={onAddTag}
      onRemove={onRemoveTag}
      onClear={onClear}
      onSelectPage={onSelectPage}
      onSelectAll={onSelectAll}
      edit={<MetaControls selected={selected} busy={busy} onEdit={onEdit} />}
      actions={
        <>
          {ids.length > 1 && (
            <button
              type="button"
              disabled={ids.length < 2 || ids.length > 4}
              onClick={onCompare}
              title="2 bis 4 ausgewählte Bilder nebeneinander vergleichen"
              className="rounded-md border border-amber-800 px-2.5 py-1 text-xs text-amber-200 hover:bg-amber-900/40 disabled:border-neutral-800 disabled:text-neutral-600"
            >
              ⧉ Vergleichen
            </button>
          )}
          {ids.length === 1 && selected.length === 1 && (
            <button
              type="button"
              onClick={() => onSimilar(selected[0])}
              className="rounded-md border border-emerald-800 px-2.5 py-1 text-xs text-emerald-200 hover:bg-emerald-900/50"
            >
              ≈ Ähnliche
            </button>
          )}
          <button
            type="button"
            onClick={onEditFields}
            title="Titel, Beschreibung, Urheber, Herausgeber, Rechte und Notizen bearbeiten"
            className="rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-200 hover:bg-neutral-800"
          >
            ✎ Felder
          </button>
          <button
            type="button"
            disabled={busy || protectedFiles || tooMany}
            onClick={onDelete}
            title={
              protectedFiles
                ? PROTECTED_HINT
                : tooMany
                  ? tooManyHint
                  : "Dateien samt JSON/XMP in den Papierkorb-Ordner verschieben"
            }
            className="rounded-md border border-red-800 px-2.5 py-1 text-xs text-red-200 hover:bg-red-900/50 disabled:opacity-50"
          >
            🗑 Löschen
          </button>
        </>
      }
      more={
        <>
          {!tooMany && <UpscaleControls imageIds={ids} options={upscaleOptions} onStarted={onUpscaleStarted} />}
          <ExportMenu target={exportTarget} scope={`${ids.length} ausgewählte Bilder`} compact dropUp />
          <CopyPasteControls
            canCopy={ids.length === 1 && selected.length === 1}
            copied={copied}
            options={pasteOptions}
            busy={busy}
            onCopy={() => onCopy(selected[0])}
            onPaste={onPaste}
            onOptions={onPasteOptions}
          />
          {upscaled > 0 && (
            <button
              type="button"
              disabled={busy || protectedFiles}
              onClick={onRestoreOriginal}
              title={
                protectedFiles
                  ? PROTECTED_HINT
                  : "Die Originale wieder zeigen; die hochskalierten Dateien kommen in den Papierkorb-Ordner"
              }
              className="rounded-md border border-violet-800 px-2.5 py-1 text-xs text-violet-200 hover:bg-violet-900/50 disabled:opacity-50"
            >
              ↶ Original{upscaled > 1 ? `e (${upscaled})` : ""} wiederherstellen
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={onRemove}
            title="Aus dem Katalog entfernen, Dateien bleiben"
            className="ml-auto rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-300 hover:bg-neutral-800 disabled:opacity-50"
          >
            Aus Katalog entfernen
          </button>
        </>
      }
    />
  );
}
