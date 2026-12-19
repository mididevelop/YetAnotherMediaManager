import type { CatalogImage } from "./types";

/** The AI factor and the final size of an upscaled video (as `video_target` in Python). */
export interface VideoTarget {
  factor: number;
  width: number;
  height: number;
}

const FACTORS = [2, 4];
const even = (value: number) => Math.max(2, Math.round(value / 2) * 2);

/**
 * How a `width` × `height` video is upscaled: the smallest factor that brings the long
 * side to `maxSide`, then scaled down to exactly that, aspect ratio kept; `null` when it
 * is that large already. The server decides; this is the preview of the selection bar.
 */
export function videoTarget(width: number, height: number, maxSide: number): VideoTarget | null {
  const long = Math.max(width, height);
  if (width <= 0 || height <= 0 || long >= maxSide) return null;
  const factor = FACTORS.find((f) => long * f >= maxSide) ?? FACTORS[FACTORS.length - 1];
  const scale = Math.min(factor, maxSide / long);
  return { factor, width: even(width * scale), height: even(height * scale) };
}

/** The size the video started with (its original once it shows an upscaled file). */
export function sourceSize(image: CatalogImage): [number, number] | null {
  const width = image.original ? image.original.width : image.width;
  const height = image.original ? image.original.height : image.height;
  return width && height ? [width, height] : null;
}

/**
 * Whether Video2X upscales `image`: a video, or a GIF (its original once it shows the
 * upscaled WebP). Only animated GIFs are taken; the server refuses still ones.
 */
export function upscalesAsVideo(image: CatalogImage): boolean {
  if (image.media_type === "video") return true;
  return (image.original?.filename ?? image.filename).toLowerCase().endsWith(".gif");
}
