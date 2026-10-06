import type { CatalogImage, ImageEdit } from "./types";

/** Whether the key goes to a text field or a select (shortcuts must not react). */
export function isTyping(event: KeyboardEvent): boolean {
  const target = event.target;
  return (
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement ||
    target instanceof HTMLSelectElement ||
    (target instanceof HTMLElement && target.isContentEditable)
  );
}

/**
 * Darktable's metadata keys for `images`: `0`–`5` stars, `R` reject, `F1`–`F5` color
 * labels. Toggles (reject, labels) switch off only when every image has them.
 */
export function editForKey(event: KeyboardEvent, images: CatalogImage[]): ImageEdit | null {
  if (!images.length || event.ctrlKey || event.metaKey || event.altKey) return null;
  if (/^[0-5]$/.test(event.key)) return { rating: Number(event.key) };
  if (event.key === "r" || event.key === "R") return { rejected: !images.every((i) => i.rejected) };
  if (/^F[1-5]$/.test(event.key)) {
    const label = Number(event.key.slice(1)) - 1;
    const all = images.every((i) => i.color_labels.includes(label));
    return all ? { remove_labels: [label] } : { add_labels: [label] };
  }
  return null;
}

/** Number of columns of a CSS grid element. */
export function gridColumns(grid: HTMLElement | null): number {
  if (!grid) return 1;
  return Math.max(1, getComputedStyle(grid).gridTemplateColumns.split(" ").filter(Boolean).length);
}
