import { formatBytes, formatClock, formatDimensions, type LightboxItem } from "@yamm/ui";
import { catalogDisplayUrl, catalogThumbnailUrl } from "../api";
import { needsConversion } from "../playback";
import type { CatalogImage } from "../types";
import { PlaybackFallback } from "./PlaybackFallback";

/**
 * The lightbox entry of a catalog image (without the side panel of the open image).
 * `onReplaced` gets the id of a video that was replaced by a browser-playable version.
 */
export function catalogLightboxItem(img: CatalogImage, onReplaced?: (id: number) => void): LightboxItem {
  const video = img.media_type === "video";
  const companion = img.raw ? img.companion : null;
  return {
    key: String(img.id),
    src: catalogDisplayUrl(img.id, img.filename),
    video,
    pdf: img.media_type === "pdf",
    poster: video ? catalogThumbnailUrl(img.id, 512, img.filename) : undefined,
    unplayable: video ? <PlaybackFallback image={img} onReplaced={onReplaced} /> : undefined,
    playable: video ? !needsConversion(img) : undefined,
    title: img.path,
    details: [
      formatDimensions(img.width, img.height),
      img.duration != null ? formatClock(img.duration) : null,
      img.file_size != null ? formatBytes(img.file_size) : null,
      companion ? `+ ${companion.filename}${companion.size != null ? ` ${formatBytes(companion.size)}` : ""}` : null,
    ]
      .filter(Boolean)
      .join(" · "),
    views: companion
      ? [
          { label: "JPEG", src: catalogDisplayUrl(img.id, img.filename), title: `Das JPEG der Kamera: ${companion.filename}` },
          {
            label: "RAW-Vorschau",
            src: catalogDisplayUrl(img.id, img.filename, true),
            title: `Die Vorschau aus der RAW-Datei: ${img.filename}`,
          },
        ]
      : undefined,
    keys: "0–5 Sterne · R ablehnen · F1–F5 Farben · S Diashow",
    links: img.upscales.map((u) => ({
      label: `⤢ ${u.scale}× ${u.name}`,
      href: u.url,
      title: `Hochskaliert mit ${u.model} – in neuem Tab öffnen`,
    })),
  };
}
