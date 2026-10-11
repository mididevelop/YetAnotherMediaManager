import type { SeriesKind } from "./types";

/** How a series came about, in words. */
export const SERIES_KINDS: Record<SeriesKind, string> = {
  camera: "Serienbilder",
  ai_batch: "KI-Batch",
  ai_variation: "KI-Variation",
  similar: "Ähnliche Bilder",
  manual: "Serie",
  darktable: "Darktable-Gruppe",
};
