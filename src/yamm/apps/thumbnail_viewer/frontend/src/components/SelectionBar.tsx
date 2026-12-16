import { artistTagsOf } from "../artists";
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
import { PROTECTED_HINT, useFeature, useProtectedFiles } from "../catalog";
import type { MoveWay } from "../hooks/useReorder";
import { ActionMenu, MENU_ENTRY, MenuLine } from "./ActionMenu";
import { CopyPasteControls } from "./CopyPasteControls";
import { ExportMenu } from "./ExportMenu";
import { MetaControls } from "./MetaControls";
import { TagEditor } from "./TagEditor";
import { UpscaleControls } from "./UpscaleControls";
import { VideoUpscaleControls } from "./VideoUpscaleControls";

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
  onAddTag: (paths: string[]) => void;
  onRemoveTag: (tagId: number) => void;
  onClear: () => void;
  onSelectPage: () => void;
  onSelectAll: () => void;
  onEdit: (change: ImageEdit) => void;
  onCompare: () => void;
  /** Start a slideshow over the selection, `dialog`: settings first (absent: one is starting). */
  onSlideshow?: (dialog: boolean) => void;
  onSimilar: (image: CatalogImage) => void;
  /** Rank the filtered images by content likeness (absent: no search by content). */
  onSimilarContent?: (image: CatalogImage) => void;
  onUpscaleStarted: (job: UpscaleJob) => void;
  /** Upscaled videos (Video2X) ended: reload these catalog videos. */
  onVideosUpscaled: (ids: number[]) => void;
  onEditFields: () => void;
  onCopy: (image: CatalogImage) => void;
  onPaste: () => void;
  onPasteOptions: (options: PasteOptions) => void;
  onRemove: () => void;
  onDelete: () => void;
  onRestoreOriginal: () => void;
  /** Join the selected RAW file and JPEG to one pair (absent: the selection is no such two). */
  onJoinPair?: () => void;
  /** Make one series of the selection. */
  onMakeSeries: () => void;
  /** Take the selected images out of their series. */
  onLeaveSeries: () => void;
  /** Make the one selected image the cover of its series (only while a series is open). */
  onSetCover?: () => void;
  /** Make the one selected image the cover of one of its artists (spec: artists; absent: no artists). */
  onArtistCover?: (tagPath: string) => void;
  /** Put the other selected images (and whole stacks) into the series of the first (absent: nothing to join). */
  join?: { name: string; merged: number; onJoin: () => void };
  /** Split the opened series before the one selected image. */
  onSplit?: () => void;
  /**
   * Change the order of the opened series or album: whether the selection can move that way, and
   * move it (`blocked`: why not at all now).
   */
  order?: { of: "Serie" | "Album"; can: (way: MoveWay) => boolean; onMove: (way: MoveWay) => void; blocked?: string };
  /** Put the selected images into an album (opens the choice). */
  onAddToAlbum: () => void;
  /** Take the selected images out of the opened album. */
  onTakeFromAlbum?: () => void;
  /** Selected stacks stand for all their images (absent: no stack selected). */
  wholeStacks?: { on: boolean; images: number; onChange: (on: boolean) => void };
  /** Review tag suggestions for each selected image (absent: no search by content). */
  onSuggestTags?: () => void;
  /** Let the image model write titles and descriptions (absent: no captioner). */
  onDescribe?: () => void;
  /** Join the selected GIF snippets into one GIF. */
  onJoinGifs?: () => void;
  /** Make a video of the selected images (absent: no `video` extra). */
  onImageVideo?: () => void;
  /** Convert the selected PSD images into JPEG files. */
  onConvertPsd: () => void;
  /** Repair the truncated files among the selected images. */
  onRepair: () => void;
  /** Rename the files of the selection to one scheme (preview first). */
  onRenameFiles?: () => void;
  /** Make the selection one variant group: the duplicate scan no longer pairs them (absent: not offered). */
  onMarkVariants?: () => void;
  /** Take the selected images out of their variant groups. */
  onUnmarkVariants?: () => void;
}

const MOVES: [MoveWay, string, string][] = [
  ["first", "⇤", "An den Anfang"],
  ["left", "←", "Eine Stelle nach vorn"],
  ["right", "→", "Eine Stelle nach hinten"],
  ["last", "⇥", "Ans Ende"],
];

const SERIES_BUTTON =
  "rounded-md border border-teal-800 px-2.5 py-1 text-xs text-teal-100 hover:bg-teal-900/50 disabled:opacity-50";

const ALBUM_BUTTON =
  "rounded-md border border-fuchsia-800 px-2.5 py-1 text-xs text-fuchsia-100 hover:bg-fuchsia-900/50 disabled:opacity-50";

/**
 * Bottom bar for the selected catalog images: reject, rating, labels, tags; compare,
 * similar and slideshow directly, the rest in the menus "Bearbeiten", "Ordnen" and
 * "Dateien"; delete last; the controls of an opened series or album in a row below.
 */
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
  onSlideshow,
  onSimilar,
  onSimilarContent,
  onUpscaleStarted,
  onVideosUpscaled,
  onEditFields,
  onCopy,
  onPaste,
  onPasteOptions,
  onRemove,
  onDelete,
  onRestoreOriginal,
  onJoinPair,
  onMakeSeries,
  onLeaveSeries,
  onSetCover,
  onArtistCover,
  join,
  onSplit,
  order,
  onAddToAlbum,
  onTakeFromAlbum,
  wholeStacks,
  onSuggestTags,
  onDescribe,
  onJoinGifs,
  onImageVideo,
  onConvertPsd,
  onRepair,
  onRenameFiles,
  onMarkVariants,
  onUnmarkVariants,
}: Props) {
  const protectedFiles = useProtectedFiles();
  // deleting and upscaling go file by file: not for huge selections
  const tooMany = ids.length > ID_CHUNK;
  // only videos selected (and loaded): they are upscaled by Video2X, not Upscayl
  const videoUpscale = useFeature("video_upscale");
  const onlyVideos =
    selected.length > 0 && selected.length === ids.length && selected.every((img) => img.media_type === "video");
  const tooManyHint = `Höchstens ${ID_CHUNK.toLocaleString("de-DE")} Bilder auf einmal`;
  const upscaled = selected.filter((img) => img.original).length;
  const inSeries = selected.filter((img) => img.series).length;
  const single = ids.length === 1 && selected.length === 1 ? selected[0] : null;
  const canBeCover = onSetCover && single?.series && single.series.cover_id !== single.id;
  // a rejected image is never an artist's cover
  const artistCovers = onArtistCover && single && !single.rejected ? artistTagsOf(single.tags).slice(0, 3) : [];
  const isPsd = selected.some((img) => /\.psd$/i.test(img.filename));
  const truncated = selected.filter((img) => img.file_damage === "truncated").length;
  const gifs =
    onJoinGifs && ids.length > 1 && selected.length === ids.length && selected.every((img) => /\.gif$/i.test(img.filename));
  const context = wholeStacks || join || (onSplit && single && (single.series?.position ?? 0) > 0) || order || canBeCover || artistCovers.length > 0 || onTakeFromAlbum;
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
      suggest={onSimilarContent !== undefined}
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
          {ids.length === 1 && selected.length === 1 && onSimilarContent && (
            <button
              type="button"
              onClick={() => onSimilarContent(selected[0])}
              title="Die gefilterten Bilder nach inhaltlicher Ähnlichkeit zu diesem Bild ordnen (Inhaltssuche)"
              className="rounded-md border border-violet-800 px-2.5 py-1 text-xs text-violet-200 hover:bg-violet-900/50"
            >
              ◈ Ähnlicher Inhalt
            </button>
          )}
          <button
            type="button"
            disabled={!onSlideshow}
            onClick={(e) => onSlideshow?.(e.shiftKey)}
            aria-label="▶ Diashow"
            title="Diashow nur über die ausgewählten Bilder (ohne abgelehnte) · Shift+Klick: Einstellungen"
            className="rounded-md border border-neutral-700 px-2 py-1 text-xs text-neutral-200 hover:bg-neutral-800 disabled:opacity-50"
          >
            ▶
          </button>

          <ActionMenu label="Bearbeiten">
            {ids.length > 1 && onSuggestTags && (
              <button
                type="button"
                data-closes
                disabled={busy}
                onClick={onSuggestTags}
                title="Für jedes ausgewählte Bild Tags vorschlagen (ähnliche getaggte Bilder, Bildinhalt), prüfen und vergeben"
                className={MENU_ENTRY}
              >
                ◈ Tags vorschlagen
              </button>
            )}
            <button
              type="button"
              data-closes
              onClick={onEditFields}
              title="Titel, Beschreibung, Urheber, Herausgeber, Rechte und Notizen bearbeiten"
              className={MENU_ENTRY}
            >
              ✎ Felder
            </button>
            {onDescribe && (
              <button
                type="button"
                data-closes
                disabled={busy}
                onClick={onDescribe}
                title="Ein Bildmodell schreibt Titel und Beschreibung (im Hintergrund)"
                className={MENU_ENTRY}
              >
                ✎ Beschreiben (KI)
              </button>
            )}
            {onRenameFiles && (
              <button
                type="button"
                data-closes
                disabled={busy || protectedFiles}
                onClick={onRenameFiles}
                title={
                  protectedFiles
                    ? PROTECTED_HINT
                    : "Dateinamen der ausgewählten Bilder einheitlich machen (klein, ohne Hashes und Post-IDs, -001 bei gleichen Namen) – erst eine Vorschau"
                }
                className={MENU_ENTRY}
              >
                Aa Dateinamen …
              </button>
            )}
            <MenuLine label="Metadaten">
              <CopyPasteControls
                canCopy={ids.length === 1 && selected.length === 1}
                copied={copied}
                options={pasteOptions}
                busy={busy}
                onCopy={() => onCopy(selected[0])}
                onPaste={onPaste}
                onOptions={onPasteOptions}
              />
            </MenuLine>
          </ActionMenu>

          <ActionMenu label="Ordnen">
            <button
              type="button"
              data-closes
              disabled={busy}
              onClick={onAddToAlbum}
              title="Die ausgewählten Bilder an ein Album anhängen oder ein neues daraus machen (feste Reihenfolge, z. B. für eine Diashow)"
              className={MENU_ENTRY}
            >
              ▦ Zu Album …
            </button>
            {ids.length > 1 && (
              <button
                type="button"
                data-closes
                disabled={busy || ids.length > 10_000}
                onClick={onMakeSeries}
                title="Die ausgewählten Bilder zu einer Serie zusammenfassen (Stapel mit Titelbild); sie verlassen ihre bisherige Serie"
                className={MENU_ENTRY}
              >
                ▤ Als Serie
              </button>
            )}
            {inSeries > 0 && (
              <button
                type="button"
                data-closes
                disabled={busy}
                onClick={onLeaveSeries}
                title="Die Bilder aus ihrer Serie nehmen; eine Serie mit nur einem Bild wird aufgelöst"
                className={MENU_ENTRY}
              >
                Aus Serie lösen{inSeries > 1 ? ` (${inSeries})` : ""}
              </button>
            )}
            {onMarkVariants && ids.length > 1 && (
              <button
                type="button"
                data-closes
                disabled={busy}
                onClick={onMarkVariants}
                title="Gewollte Varianten: der Duplikat-Scan meldet diese Bilder nicht mehr untereinander (eine Kopie anderswo weiterhin)"
                className={MENU_ENTRY}
              >
                ≠ Varianten
              </button>
            )}
            {onUnmarkVariants && (
              <button
                type="button"
                data-closes
                disabled={busy}
                onClick={onUnmarkVariants}
                title="Die Bilder aus ihrer Variantengruppe nehmen: der Duplikat-Scan vergleicht sie wieder untereinander"
                className={MENU_ENTRY}
              >
                ≠ aufheben
              </button>
            )}
            {onJoinPair && (
              <button
                type="button"
                data-closes
                disabled={busy}
                onClick={onJoinPair}
                title="Die Einträge der RAW-Datei und ihres JPEGs zu einem Paar verbinden"
                className={MENU_ENTRY}
              >
                ⇄ Zu Paar verbinden
              </button>
            )}
          </ActionMenu>

          <ActionMenu label="Dateien">
            {(close) => (
              <>
                {onlyVideos ? (
                  videoUpscale && (
                    <MenuLine>
                      <VideoUpscaleControls videos={selected} onFinished={onVideosUpscaled} />
                    </MenuLine>
                  )
                ) : (
                  !tooMany && (
                    <MenuLine>
                      <UpscaleControls imageIds={ids} options={upscaleOptions} onStarted={onUpscaleStarted} />
                    </MenuLine>
                  )
                )}
                {upscaled > 0 && (
                  <button
                    type="button"
                    data-closes
                    disabled={busy || protectedFiles}
                    onClick={onRestoreOriginal}
                    title={
                      protectedFiles
                        ? PROTECTED_HINT
                        : "Die Originale wieder zeigen; die hochskalierten Dateien kommen in den Papierkorb-Ordner"
                    }
                    className={MENU_ENTRY}
                  >
                    ↶ Original{upscaled > 1 ? `e (${upscaled})` : ""} wiederherstellen
                  </button>
                )}
                {isPsd && (
                  <button
                    type="button"
                    data-closes
                    disabled={busy || protectedFiles}
                    onClick={onConvertPsd}
                    title={
                      protectedFiles
                        ? PROTECTED_HINT
                        : "Die ausgewählten PSD-Dateien als JPEG daneben speichern; die Katalogbilder zeigen danach das JPEG"
                    }
                    className={MENU_ENTRY}
                  >
                    ⇄ PSD → JPEG
                  </button>
                )}
                {truncated > 0 && (
                  <button
                    type="button"
                    data-closes
                    disabled={busy || protectedFiles}
                    onClick={onRepair}
                    title={
                      protectedFiles
                        ? PROTECTED_HINT
                        : "Abgeschnittene Dateien als vollständige Datei neu schreiben (zuschneiden oder graue Fläche behalten); die alte Datei kommt in den Papierkorb"
                    }
                    className={MENU_ENTRY}
                  >
                    ✚ Reparieren{truncated > 1 ? ` (${truncated})` : ""}
                  </button>
                )}
                {gifs && (
                  <button
                    type="button"
                    data-closes
                    disabled={busy || ids.length > 200}
                    onClick={onJoinGifs}
                    title="Experimentell: die animierten GIFs in der passenden Reihenfolge zu einem GIF verbinden (Vorschlag aus den Randbildern, zum Prüfen)"
                    className={MENU_ENTRY}
                  >
                    ⧉ GIFs zusammenführen
                  </button>
                )}
                {onImageVideo && (
                  <button
                    type="button"
                    data-closes
                    disabled={busy || ids.length > 10_000}
                    onClick={onImageVideo}
                    title={
                      ids.length > 10_000
                        ? "Höchstens 10.000 Bilder in einem Video"
                        : "Aus den ausgewählten Bildern ein Video machen: jedes Bild ein Frame (z. B. Einzelbilder einer Animation) oder eine Diashow"
                    }
                    className={MENU_ENTRY}
                  >
                    🎞 Video erstellen…
                  </button>
                )}
                <hr className="my-1 border-neutral-800" />
                <ExportMenu menu target={exportTarget} scope="die Auswahl" onChosen={close} />
                <hr className="my-1 border-neutral-800" />
                <button
                  type="button"
                  data-closes
                  disabled={busy}
                  onClick={onRemove}
                  title="Aus dem Katalog entfernen, Dateien bleiben"
                  className={MENU_ENTRY}
                >
                  Aus Katalog entfernen
                </button>
              </>
            )}
          </ActionMenu>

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
      context={
        context ? (
          <>
            {wholeStacks && (
              <label
                className="flex items-center gap-1 text-xs text-teal-100"
                title="An: Bewertung, Farben, Tags, Ablehnen, Entfernen und Löschen gelten für alle Bilder der ausgewählten Stapel. Aus: nur für die sichtbaren Titelbilder."
              >
                <input
                  type="checkbox"
                  checked={wholeStacks.on}
                  onChange={(e) => wholeStacks.onChange(e.target.checked)}
                />
                Ganze Stapel{wholeStacks.on ? ` (${wholeStacks.images} Bilder)` : ""}
              </label>
            )}
            {join && (
              <button
                type="button"
                disabled={busy}
                onClick={join.onJoin}
                title={
                  join.merged > 0
                    ? `Die Serien und Bilder der Auswahl in die Serie „${join.name}“ zusammenführen; die anderen Serien lösen sich auf`
                    : `Die Bilder der Auswahl ans Ende der Serie „${join.name}“ setzen`
                }
                className={SERIES_BUTTON}
              >
                {join.merged > 0 ? `▤ Serien zusammenführen (${join.merged + 1})` : "▤ Zur Serie hinzufügen"}
              </button>
            )}
            {onSplit && single && (single.series?.position ?? 0) > 0 && (
              <button
                type="button"
                disabled={busy}
                onClick={onSplit}
                title="Dieses Bild und alle folgenden zu einer neuen Serie machen"
                className={SERIES_BUTTON}
              >
                ✂ Ab hier teilen
              </button>
            )}
            {order && (
              <span className="flex gap-1" role="group" aria-label={order.of === "Serie" ? "Reihenfolge in der Serie" : "Reihenfolge im Album"}>
                {MOVES.map(([way, label, hint]) => (
                  <button
                    key={way}
                    type="button"
                    disabled={busy || order.blocked !== undefined || !order.can(way)}
                    onClick={() => order.onMove(way)}
                    title={order.blocked ?? `${hint} (oder Bild auf ein anderes ziehen)`}
                    className={SERIES_BUTTON}
                  >
                    {label}
                  </button>
                ))}
              </span>
            )}
            {canBeCover && (
              <button
                type="button"
                disabled={busy}
                onClick={onSetCover}
                title="Dieses Bild zeigt künftig den Stapel der Serie"
                className={SERIES_BUTTON}
              >
                ★ Als Titelbild
              </button>
            )}
            {artistCovers.map((path) => (
              <button
                key={path}
                type="button"
                disabled={busy}
                onClick={() => onArtistCover?.(path)}
                title="Dieses Bild zeigt künftig die Karte des Artists im Tab „Artists“"
                className={SERIES_BUTTON}
              >
                ★ Titelbild: {path.split("|")[1]}
              </button>
            ))}
            {onTakeFromAlbum && (
              <button
                type="button"
                disabled={busy}
                onClick={onTakeFromAlbum}
                title="Nur aus diesem Album nehmen; die Bilder bleiben im Katalog"
                className={ALBUM_BUTTON}
              >
                Aus Album nehmen
              </button>
            )}
          </>
        ) : undefined
      }
    />
  );
}
