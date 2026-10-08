import { formatDimensions } from "@yamm/ui";
import type { UpscaledOriginal } from "./types";

/** "Hochskaliert (2×, upscayl-standard-4x) von a.jpeg, 1024 × 1536" */
export function describeOriginal(original: UpscaledOriginal): string {
  const how = [original.scale ? `${original.scale}×` : null, original.model].filter(Boolean).join(", ");
  return `Hochskaliert${how ? ` (${how})` : ""} von ${original.filename}, ${formatDimensions(original.width, original.height)}`;
}
