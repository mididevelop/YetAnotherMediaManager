import { mediaApi, type ExifInfo } from "@yamm/ui";
import { useEffect, useState } from "react";
import { cameraName, formatExposure } from "../camera";

/** EXIF data read so far, by path (`null`: the file has none or could not be read). */
const cache = new Map<string, ExifInfo | null>();
/** Hovering this long (ms) reads the EXIF data: sweeping over the grid asks for nothing. */
const DELAY = 300;

const dateTime = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium", timeStyle: "short" });

/** The lines shown: date, camera, lens, exposure (empty: nothing worth showing). */
function exifLines(exif: ExifInfo): string[] {
  const exposure = [
    exif.exposure_time ? formatExposure(exif.exposure_time) : null,
    exif.aperture ? `f/${Number(exif.aperture.toFixed(1))}` : null,
    exif.iso ? `ISO ${exif.iso}` : null,
    exif.focal_length ? `${Number(exif.focal_length.toFixed(1))} mm` : null,
  ].filter(Boolean);
  return [
    exif.taken_at ? dateTime.format(new Date(exif.taken_at)) : "",
    cameraName(exif),
    exif.lens ?? "",
    exposure.join(" · "),
  ].filter(Boolean);
}

/**
 * The most important EXIF data of the hovered file in the folder view, laid over the
 * bottom of its thumbnail; shown only when the file has any.
 */
export function ExifOverlay({ path }: { path: string }) {
  const [exif, setExif] = useState<ExifInfo | null | undefined>(() => cache.get(path));

  useEffect(() => {
    if (cache.has(path)) {
      setExif(cache.get(path));
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      mediaApi
        .exif(path)
        .catch(() => null)
        .then((info) => {
          cache.set(path, info);
          if (!cancelled) setExif(info);
        });
    }, DELAY);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [path]);

  const lines = exif ? exifLines(exif) : [];
  if (lines.length === 0) return null;
  return (
    <span
      className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col gap-0.5 bg-black/75 px-2 py-1.5 text-[11px] leading-tight text-neutral-200"
      aria-label="EXIF-Daten"
    >
      {lines.map((line) => (
        <span key={line} className="truncate">
          {line}
        </span>
      ))}
    </span>
  );
}
