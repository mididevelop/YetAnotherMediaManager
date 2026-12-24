import { formatBytes, formatClock, formatDimensions, type LightboxItem } from "@yamm/ui";
import { catalogDisplayUrl, catalogThumbnailUrl, fileKey, thumbKey } from "../api";
import type { CatalogImage } from "../types";
import { PlaybackFallback } from "./PlaybackFallback";

/**
 * The lightbox entry of a catalog image (without the side panel of the open image).
 * `onReplaced` gets the id of a video that was replaced by a browser-playable version;
 * `onPoster` the second a video's poster frame is to show (`null`: chosen by YAMM).
 */
export function catalogLightboxItem(
  img: CatalogImage,
  onReplaced?: (id: number) => void,
  onPoster?: (id: number, seconds: number | null) => void,
): LightboxItem {
  const video = img.media_type === "video";
  const companion = img.raw ? img.companion : null;
  return {
    key: String(img.id),
    src: catalogDisplayUrl(img.id, fileKey(img)),
    video,
    pdf: img.media_type === "pdf",
    poster: video ? catalogThumbnailUrl(img.id, 512, thumbKey(img)) : undefined,
    unplayable: video ? <PlaybackFallback image={img} onReplaced={onReplaced} /> : undefined,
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
          { label: "JPEG", src: catalogDisplayUrl(img.id, fileKey(img)), title: `Das JPEG der Kamera: ${companion.filename}` },
          {
            label: "RAW-Vorschau",
            src: catalogDisplayUrl(img.id, fileKey(img), true),
            title: `Die Vorschau aus der RAW-Datei: ${img.filename}`,
          },
        ]
      : undefined,
    keys: "0–5 Sterne · R ablehnen · F1–F5 Farben · S Diashow",
    videoActions:
      video && onPoster
        ? [
            {
              label: "🖼 Als Vorschaubild",
              title: "Das gerade gezeigte Bild des Videos wird sein Vorschaubild (Kachel und Suche)",
              onTime: (seconds) => onPoster(img.id, Math.floor(seconds * 100) / 100),
            },
            ...(img.poster_time != null
              ? [
                  {
                    label: "Vorschaubild automatisch",
                    title: `Gewählt bei ${formatClock(img.poster_time)}; YAMM wählt es wieder selbst (überspringt dunkle Anfänge)`,
                    onTime: () => onPoster(img.id, null),
                  },
                ]
              : []),
          ]
        : undefined,
    links: img.upscales.map((u) => ({
      label: `⤢ ${u.scale}× ${u.name}`,
      href: u.url,
      title: `Hochskaliert mit ${u.model} – in neuem Tab öffnen`,
    })),
  };
}
