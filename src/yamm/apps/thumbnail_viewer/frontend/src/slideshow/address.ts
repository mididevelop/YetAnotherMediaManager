/**
 * The address that starts a slideshow when the page loads (`specs/diashow.md` 4.1):
 * `…/#slideshow?collection=<id>`, optionally `&shuffle=1&seconds=8`. A second window or
 * a TV's browser can show a collection this way.
 */
import { MAX_SECONDS, MIN_SECONDS } from "./timing.ts";

export const SLIDESHOW_HASH = "#slideshow";

export interface SlideshowAddress {
  collection: number;
  /** Mixed or in the filter's order (absent: the saved setting). */
  shuffle?: boolean;
  /** Display time in seconds (absent: the saved setting). */
  seconds?: number;
}

/** The show an address asks for, or `null` (another address, or no valid collection). */
export function parseSlideshowHash(hash: string): SlideshowAddress | null {
  const [path, query = ""] = hash.split("?", 2);
  if (path !== SLIDESHOW_HASH) return null;
  const params = new URLSearchParams(query);
  const collection = Number(params.get("collection"));
  if (!Number.isInteger(collection) || collection <= 0) return null;
  const address: SlideshowAddress = { collection };
  const shuffle = params.get("shuffle");
  if (shuffle !== null) address.shuffle = shuffle === "1" || shuffle === "true";
  const seconds = Number(params.get("seconds"));
  if (params.has("seconds") && Number.isFinite(seconds) && seconds > 0) {
    address.seconds = Math.min(MAX_SECONDS, Math.max(MIN_SECONDS, seconds));
  }
  return address;
}

/** The address of a show of `collection` (to copy for another window). */
export function slideshowHash(address: SlideshowAddress): string {
  const params = new URLSearchParams({ collection: String(address.collection) });
  if (address.shuffle !== undefined) params.set("shuffle", address.shuffle ? "1" : "0");
  if (address.seconds !== undefined) params.set("seconds", String(address.seconds));
  return `${SLIDESHOW_HASH}?${params}`;
}
