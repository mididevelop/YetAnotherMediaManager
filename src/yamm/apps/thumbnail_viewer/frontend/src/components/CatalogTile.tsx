import { formatBytes, formatClock, formatDimensions } from "@yamm/ui";
import { useState, type MouseEvent } from "react";
import { catalogThumbnailUrl, thumbKey } from "../api";
import { useFeature } from "../catalog";
import { DAMAGE_HINT, describeDamage } from "../damage";
import { ORIENTATION_LABELS, orientationOf } from "../orientation";
import { conversionText, needsConversion } from "../playback";
import type { CatalogImage } from "../types";
import { SERIES_KINDS } from "../series";
import { describeOriginal } from "../upscaled";
import { COLOR_LABELS, PROMPT_LABELS } from "./labels";
import { OrientationSign } from "./OrientationSign";
import { Stars } from "./Stars";

/** Format of a variant file from its extension (`…/img/.webp/a.webp` → `WEBP`). */
function variantFormat(path: string): string {
  return path.slice(path.lastIndexOf(".") + 1).toUpperCase();
}

interface Props {
  image: CatalogImage;
  size: number;
  selected: boolean;
  /** Under the keyboard cursor. */
  current?: boolean;
  onHover?: () => void;
  onSelect: (event: MouseEvent) => void;
  onOpen: () => void;
  /** filter by the tag; `exclude` (Alt+click): leave out its images instead */
  onTag: (path: string, exclude: boolean) => void;
  onRemoveTag: (path: string) => void;
  onRate: (rating: number) => void;
  /** Toggle the reject flag. */
  onReject: () => void;
  /** The grid shows one series: mark the cover and the place instead of a stack. */
  seriesView?: boolean;
  /** Open the series of this stack. */
  onOpenSeries?: () => void;
  /** Show the variant group of this image. */
  onOpenVariants?: () => void;
  /** Series are stacked: the image stands for its series (drawn as a stack). */
  stacked?: boolean;
  /** The order of the grid can be changed by dragging (an opened series or album). */
  sortable?: boolean;
  /** Place of the image in the opened album (from 1). */
  albumPlace?: number;
  /** Dragging starts on this tile (only while `sortable`). */
  onDragStart?: () => void;
  /** Another image is dropped on this tile: it is put before it. */
  onDropOn?: () => void;
  /** Right click: the context menu (Shift+right click keeps the browser's menu). */
  onContextMenu?: (event: MouseEvent) => void;
}

const rateTitle = (n: number, active: boolean) => (active ? "Bewertung entfernen" : `${n} Sterne vergeben`);

const dateFormat = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium" });
const dateTimeFormat = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium", timeStyle: "short" });

const DATE_SOURCES: Record<string, string> = {
  exif: "Aufnahmedatum (EXIF)",
  darktable: "Aufnahmedatum (Darktable)",
  prompt: "Erstellt (Prompt-Datei)",
  file: "Dateidatum (geändert)",
};

export function CatalogTile({
  image,
  size,
  selected,
  current = false,
  onHover,
  onSelect,
  onOpen,
  onTag,
  onRemoveTag,
  onRate,
  onReject,
  seriesView = false,
  sortable: canSort = false,
  albumPlace,
  onOpenSeries,
  onOpenVariants,
  stacked = false,
  onDragStart,
  onDropOn,
  onContextMenu,
}: Props) {
  // the thumbnail request failed (e.g. a damaged file not checked yet)
  const [broken, setBroken] = useState(false);
  const orientation = useFeature("orientation") ? orientationOf(image.width, image.height) : null;
  const dimensions = formatDimensions(image.width, image.height);
  const fileSize = image.file_size != null ? ` · ${formatBytes(image.file_size)}` : "";
  const series = image.series ?? null;
  const variants = image.variants ?? [];
  const stack = series !== null && !seriesView;
  const sortable = canSort && onDragStart !== undefined;
  return (
    <figure
      onMouseEnter={onHover}
      onContextMenu={
        onContextMenu
          ? (e) => {
              if (e.shiftKey) return;
              e.preventDefault();
              onContextMenu(e);
            }
          : undefined
      }
      draggable={sortable || undefined}
      onDragStart={
        sortable
          ? (e) => {
              e.dataTransfer.effectAllowed = "move";
              e.dataTransfer.setData("text/plain", image.filename);
              onDragStart();
            }
          : undefined
      }
      onDragOver={sortable ? (e) => e.preventDefault() : undefined}
      onDrop={
        sortable
          ? (e) => {
              e.preventDefault();
              onDropOn?.();
            }
          : undefined
      }
      aria-current={current || undefined}
      className={`group relative flex flex-col overflow-hidden rounded-lg border bg-neutral-900 ${stack && stacked ? "shadow-[3px_3px_0_-1px_#3f3f46,6px_6px_0_-2px_#27272a] " : ""}${current ? "outline-2 outline-offset-2 outline-amber-400/80 " : ""}${
        selected
          ? "border-sky-500 ring-2 ring-sky-500/40"
          : image.rejected
            ? "border-red-900 opacity-60"
            : "border-neutral-800 hover:border-neutral-600"
      }`}
    >
      <button
        type="button"
        onClick={(e) => (e.ctrlKey || e.metaKey || e.shiftKey ? onSelect(e) : onOpen())}
        title={`${image.path}\nKlick: Vollbild · Strg/Shift+Klick: auswählen`}
        className="relative flex aspect-square w-full items-center justify-center bg-[repeating-conic-gradient(#1c1c1c_0_25%,#141414_0_50%)] bg-[length:16px_16px]"
        style={{ maxHeight: size }} // square while the column is narrower than the tile size
      >
        {image.missing ? (
          <span className="flex flex-col items-center gap-1 px-3 text-center text-xs text-red-300" title={image.source_path}>
            <span className="text-2xl">⚠</span>
            Datei fehlt
            <span className="break-all text-neutral-500">{image.source_path}</span>
          </span>
        ) : image.file_damage === "unreadable" || broken ? (
          <span
            className="flex flex-col items-center gap-1 px-3 text-center text-xs text-amber-200"
            title={`${describeDamage(image)?.text}\n${DAMAGE_HINT}`}
          >
            <span className="text-2xl">⚠</span>
            {broken && !image.file_damage ? "Keine Vorschau möglich" : "Datei nicht lesbar"}
            <span className="line-clamp-3 break-all text-neutral-500">{image.file_error}</span>
          </span>
        ) : (
          <img
            src={catalogThumbnailUrl(image.id, size <= 256 ? 256 : 512, thumbKey(image))}
            alt={image.filename}
            loading="lazy"
            onError={() => setBroken(true)}
            className="max-h-full max-w-full object-contain"
          />
        )}
        {image.media_type === "pdf" && (
          <span
            className="absolute right-2 bottom-2 rounded-md bg-red-800/90 px-1.5 py-0.5 text-xs font-medium text-white"
            title="PDF – Klick zeigt das Dokument"
          >
            PDF
          </span>
        )}
        {image.raw && (
          <span
            className="absolute right-2 bottom-2 rounded-md bg-violet-800/90 px-1.5 py-0.5 text-xs font-medium text-white"
            title={
              image.companion
                ? `Kamera-RAW mit JPEG: ${image.filename} + ${image.companion.filename}`
                : `Kamera-RAW: ${image.filename} (Vorschau aus der Datei)`
            }
          >
            {image.companion ? "RAW+JPG" : "RAW"}
          </span>
        )}
        {image.media_type === "video" && (
          <span
            className={`absolute right-2 bottom-2 rounded-md px-1.5 py-0.5 text-xs font-medium text-white ${needsConversion(image) ? "bg-amber-700/90" : "bg-black/70"}`}
            title={
              needsConversion(image)
                ? `Video – nicht jeder Browser spielt es ab; wenn nicht, bietet der Player die Umwandlung an.\n${conversionText(image.video_playback)}`
                : "Video – Klick öffnet den Player"
            }
          >
            {needsConversion(image) ? "⟳" : "▶"}
            {image.duration != null ? ` ${formatClock(image.duration)}` : ""}
          </span>
        )}
        {image.file_damage === "truncated" && (
          <span
            className="absolute bottom-2 left-2 rounded-md bg-amber-700/90 px-1.5 py-0.5 text-xs font-medium text-white"
            title={`${describeDamage(image)?.text}\n${DAMAGE_HINT}`}
          >
            ⚠ beschädigt
          </span>
        )}
        {image.distance != null && (
          <span
            className={`absolute right-2 ${image.media_type === "image" && !image.raw ? "bottom-2" : "bottom-8"} rounded-md bg-emerald-800/90 px-1.5 py-0.5 text-xs font-medium text-white`}
            title={`Kosinus-Abstand ${image.distance.toFixed(4)}`}
          >
            ≈ {Math.round((1 - image.distance) * 100)} %
          </span>
        )}
      </button>
      <span className="absolute top-2 right-2 flex items-center gap-1">
        {stack && (
          <button
            type="button"
            onClick={onOpenSeries}
            className="rounded-md bg-teal-700/90 px-1.5 py-0.5 text-xs font-medium text-white hover:bg-teal-600"
            title={`${SERIES_KINDS[series.kind]} „${series.name}“: ${series.size} Bilder – aufklappen`}
            aria-label={`Serie ${series.name} mit ${series.size} Bildern öffnen`}
          >
            ▤ {series.size}
          </button>
        )}
        {albumPlace !== undefined && (
          <span
            className="rounded-md bg-fuchsia-800/90 px-1.5 py-0.5 text-xs font-medium text-white"
            title="Platz im Album"
            aria-label={`${image.filename}: Platz ${albumPlace} im Album`}
          >
            {albumPlace}
          </span>
        )}
        {seriesView && series && (
          <span
            className={`rounded-md px-1.5 py-0.5 text-xs font-medium text-white ${series.cover_id === image.id ? "bg-teal-600/90" : "bg-neutral-800/90"}`}
            title={series.cover_id === image.id ? "Titelbild der Serie (zeigt den Stapel)" : "Platz in der Serie"}
          >
            {series.cover_id === image.id ? "★ " : ""}
            {(series.position ?? 0) + 1}/{series.size}
          </span>
        )}
        {variants.length > 0 && (
          <span
            className="rounded-md bg-neutral-800/90 px-1.5 py-0.5 text-xs font-medium text-white"
            title={`Weitere Varianten (nicht im Katalog):\n${variants.join("\n")}`}
            aria-label={`${image.filename}: weitere Varianten ${variants.map(variantFormat).join(", ")}`}
          >
            ⧉ {variants.map(variantFormat).join(" ")}
          </span>
        )}
        {image.variant_group && (
          <button
            type="button"
            onClick={onOpenVariants}
            className="rounded-md bg-amber-700/90 px-1.5 py-0.5 text-xs font-medium text-white hover:bg-amber-600"
            title={`Klick zeigt die Gruppe. Variantengruppe ${image.variant_group.id} mit ${image.variant_group.size} Bildern: der Duplikat-Scan meldet sie nicht untereinander (aufheben: auswählen, „≠ aufheben“)`}
            aria-label={`${image.filename}: Variante in einer Gruppe mit ${image.variant_group.size} Bildern`}
          >
            ≠ {image.variant_group.size}
          </button>
        )}
        {image.prompt_targets.length > 0 && (
          <span
            className="rounded-md bg-sky-700/90 px-1.5 py-0.5 text-xs font-medium text-white"
            title={`Alternativer Prompt für ${image.prompt_targets.map((t) => PROMPT_LABELS[t]).join(", ")} – im Lightbox unter „Prompt“`}
            aria-label={`${image.filename}: alternativer Prompt für ${image.prompt_targets.map((t) => PROMPT_LABELS[t]).join(", ")}`}
          >
            ⇄ {image.prompt_targets.length}
          </span>
        )}
        {image.original ? (
          <span
            className="rounded-md bg-violet-700/90 px-1.5 py-0.5 text-xs font-medium text-white"
            title={`${describeOriginal(image.original)}\nOriginal: ${image.original.path}`}
            aria-label={`${image.filename} ist hochskaliert`}
          >
            ⤢ {image.original.scale ?? ""}×
          </span>
        ) : image.upscales.length > 0 && (
          <a
            href={image.upscales[0].url}
            target="_blank"
            rel="noreferrer"
            className="rounded-md bg-violet-700/90 px-1.5 py-0.5 text-xs font-medium text-white hover:bg-violet-600"
            title={`Hochskaliert:\n${image.upscales.map((u) => `${u.name} (${u.model}, ${u.scale}×)`).join("\n")}`}
            aria-label={`${image.filename} hochskaliert öffnen`}
          >
            ⤢ {image.upscales[0].scale}×{image.upscales.length > 1 ? ` +${image.upscales.length - 1}` : ""}
          </a>
        )}
      </span>
      <label
        className={`absolute top-2 left-2 flex cursor-pointer items-center rounded-md bg-black/70 p-1.5 ${selected ? "" : "opacity-0 group-hover:opacity-100 focus-within:opacity-100 pointer-coarse:opacity-100"}`}
        onClick={(e) => {
          e.preventDefault();
          onSelect(e);
        }}
      >
        <input
          type="checkbox"
          readOnly
          checked={selected}
          className="size-4 accent-sky-500"
          aria-label={`${image.filename} auswählen`}
        />
      </label>
      <figcaption className="flex flex-col gap-1 p-2 text-xs">
        <div className="flex items-center gap-2">
          <Stars value={image.rating} onChange={onRate} title={rateTitle} className="-ml-0.5 [&_button]:text-sm" />
          <button
            type="button"
            onClick={onReject}
            aria-pressed={image.rejected}
            title={image.rejected ? "Ablehnung aufheben (R)" : "Ablehnen (R)"}
            className={`text-sm leading-none ${image.rejected ? "text-red-400 hover:text-red-300" : "text-neutral-600 opacity-0 group-hover:opacity-100 hover:text-red-400 focus-visible:opacity-100 pointer-coarse:opacity-100"}`}
          >
            ⊘
          </button>
          {image.color_labels.map((c) => (
            <span key={c} className={`size-2.5 rounded-full ${COLOR_LABELS[c]?.className ?? ""}`} />
          ))}
          <span
            className="ml-auto truncate whitespace-nowrap text-neutral-500"
            title={`${orientation ? `${ORIENTATION_LABELS[orientation]} · ` : ""}${dimensions}${fileSize}`}
          >
            {orientation && <OrientationSign orientation={orientation} />}
            {/* the sign takes the room of the spaces */}
            {orientation ? dimensions.replace(" × ", "×") : dimensions}
            {fileSize}
          </span>
        </div>
        <div className="flex justify-between gap-2 text-neutral-500">
          <span className="truncate" title={image.filename}>
            {image.filename}
          </span>
          {image.taken_at && (
            <span
              className="shrink-0"
              title={`${DATE_SOURCES[image.taken_source ?? ""] ?? "Datum"}: ${dateTimeFormat.format(new Date(image.taken_at))}`}
            >
              {dateFormat.format(new Date(image.taken_at))}
            </span>
          )}
        </div>
        {image.tags.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {image.tags.map((tag) => {
              const own = image.user_tags.includes(tag);
              return (
                <span
                  key={tag}
                  className={`flex items-center rounded ${own ? "bg-emerald-800/70 text-emerald-50" : "bg-neutral-800 text-neutral-300"}`}
                >
                  <button
                    type="button"
                    onClick={(e) => onTag(tag, e.altKey)}
                    className="rounded px-1.5 py-0.5 hover:bg-sky-700 hover:text-white"
                    title={`${tag}${image.name_tags.includes(tag) ? " (aus Datei- oder Ordnername)" : own ? "" : " (aus dem Darktable-Import)"} – nach diesem Tag filtern, Alt+Klick: Bilder mit ihm ausblenden`}
                  >
                    {tag.split("|").pop()}
                  </button>
                  <button
                    type="button"
                    onClick={() => onRemoveTag(tag)}
                    className="pr-1.5 opacity-60 hover:opacity-100"
                    aria-label={`${tag} entfernen`}
                  >
                    ✕
                  </button>
                </span>
              );
            })}
          </div>
        )}
      </figcaption>
    </figure>
  );
}
