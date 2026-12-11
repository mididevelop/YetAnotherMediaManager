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

/** The parts of a key event the shortcuts read (a `KeyboardEvent` is one). */
export type KeyPress = Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey">;

/**
 * Darktable's metadata keys for `images`: `0`–`5` stars, `R` reject, `F1`–`F5` color
 * labels. Toggles (reject, labels) switch off only when every image has them.
 */
export function editForKey(event: KeyPress, images: CatalogImage[]): ImageEdit | null {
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

/** What a key does in the grid (see `gridKeyAction`). */
export type GridKeyAction =
  | { kind: "copy"; image: CatalogImage }
  | { kind: "paste"; ids: number[] }
  | { kind: "selectAll"; ids: number[] }
  | { kind: "move"; to: number; extend: boolean }
  | { kind: "toggle"; id: number }
  | { kind: "open"; index: number }
  | { kind: "clear" }
  | { kind: "edit"; ids: number[]; edit: ImageEdit };

/** The grid's state a key acts on. */
export interface GridState {
  images: CatalogImage[];
  /** index of the image under the cursor */
  cursor: number | null;
  selected: ReadonlySet<number>;
  columns: number;
  canPaste: boolean;
}

/**
 * Lighttable keys in the grid: arrows move the cursor (Shift extends the selection),
 * Space toggles, Ctrl+A selects all loaded, Enter opens, Esc clears the selection,
 * Ctrl+C / Ctrl+V copy and paste metadata; 0–5 / R / F1–F5 act on the selection, or on
 * the image under the cursor. `null`: the key is not the grid's.
 */
export function gridKeyAction(event: KeyPress, state: GridState): GridKeyAction | null {
  const { images, cursor, selected, columns, canPaste } = state;
  if (!images.length) return null;
  const steps: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns };
  const targets = selected.size
    ? images.filter((img) => selected.has(img.id))
    : cursor !== null
      ? [images[cursor]]
      : [];
  const ctrl = event.ctrlKey || event.metaKey;
  const key = event.key.toLowerCase();
  if (ctrl && key === "c") return targets.length === 1 ? { kind: "copy", image: targets[0] } : null;
  if (ctrl && key === "v") {
    return canPaste && targets.length ? { kind: "paste", ids: targets.map((img) => img.id) } : null;
  }
  if (ctrl && key === "a") return { kind: "selectAll", ids: images.map((img) => img.id) };
  if (event.key in steps && !event.ctrlKey && !event.altKey) {
    const to = cursor === null ? 0 : cursor + steps[event.key];
    return { kind: "move", to: Math.max(0, Math.min(images.length - 1, to)), extend: event.shiftKey };
  }
  if (event.key === " ") return cursor === null ? null : { kind: "toggle", id: images[cursor].id };
  if (event.key === "Enter") return cursor === null ? null : { kind: "open", index: cursor };
  if (event.key === "Escape") return { kind: "clear" };
  const edit = editForKey(event, targets);
  return edit ? { kind: "edit", ids: targets.map((img) => img.id), edit } : null;
}

/** Number of columns of a CSS grid element. */
export function gridColumns(grid: HTMLElement | null): number {
  if (!grid) return 1;
  return Math.max(1, getComputedStyle(grid).gridTemplateColumns.split(" ").filter(Boolean).length);
}
