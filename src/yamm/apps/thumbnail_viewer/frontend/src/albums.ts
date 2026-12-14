/** Albums: collections with a fixed order of images (`specs/alben.md`), free of React and the DOM. */

import { ANY_RATING, DEFAULT_FILTERS, type Collection, type Filters } from "./types/index.ts";

/** Most images of one album (the server's `MAX_ALBUM`). */
export const MAX_ALBUM = 10_000;

/** The catalog filter that shows an album: all its images, also rejected and missing ones, in its order. */
export function albumFilters(album: Pick<Collection, "id" | "name">): Filters {
  return {
    ...DEFAULT_FILTERS,
    ...ANY_RATING,
    rejected: true,
    missing: "show",
    stackSeries: false,
    order: "album",
    album: { id: album.id, name: album.name },
  };
}

/** `filters` without the order of an album where no album is shown (the server refuses it). */
export function withValidOrder(filters: Filters): Filters {
  return filters.order === "album" && !filters.album ? { ...filters, order: DEFAULT_FILTERS.order } : filters;
}

/** What adding images to an album did, in words. */
export function describeAdded(name: string, added: number, present: number): string {
  const images = (n: number) => `${n.toLocaleString("de-DE")} ${n === 1 ? "Bild" : "Bilder"}`;
  if (added === 0) return present ? `Schon alle im Album „${name}“.` : `Keine Bilder zum Album „${name}“ hinzugefügt.`;
  const already = present ? `, ${present.toLocaleString("de-DE")} ${present === 1 ? "war" : "waren"} schon drin` : "";
  return `${images(added)} zum Album „${name}“ hinzugefügt${already}.`;
}
