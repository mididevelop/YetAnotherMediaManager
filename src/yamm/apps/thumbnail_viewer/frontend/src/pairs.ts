import { isRawName } from "@yamm/ui";
import type { CatalogImage } from "./types";

const stem = (name: string) => name.replace(/\.[^.]+$/, "").toLowerCase();

/**
 * The two single entries of a RAW file and its JPEG (same folder, same name) that can be
 * joined to a pair, as [RAW, JPEG]; null if `images` are not such two entries.
 */
export function joinablePair(images: CatalogImage[]): [CatalogImage, CatalogImage] | null {
  if (images.length !== 2) return null;
  const raw = images.find((img) => isRawName(img.filename));
  const jpeg = images.find((img) => img !== raw && /\.jpe?g$/i.test(img.filename));
  if (!raw || !jpeg || raw.companion || jpeg.companion) return null;
  if (raw.folder !== jpeg.folder || stem(raw.filename) !== stem(jpeg.filename)) return null;
  return [raw, jpeg];
}
