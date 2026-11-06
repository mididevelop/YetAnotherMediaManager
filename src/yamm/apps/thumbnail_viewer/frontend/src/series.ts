import type { SeriesIssue, SeriesKind } from "./types";

/** How a series came about, in words. */
export const SERIES_KINDS: Record<SeriesKind, string> = {
  camera: "Serienbilder",
  ai_batch: "KI-Batch",
  ai_variation: "KI-Variation",
  similar: "Ähnliche Bilder",
  manual: "Serie",
  darktable: "Darktable-Gruppe",
};

/** The loaded images with `moved` put before the image `beforeId` (`null`: at the end), in their old order. */
export function moveBlock<T extends { id: number }>(list: T[], moved: Set<number>, beforeId: number | null): T[] {
  const block = list.filter((item) => moved.has(item.id));
  const rest = list.filter((item) => !moved.has(item.id));
  const at = beforeId === null ? rest.length : rest.findIndex((item) => item.id === beforeId);
  if (at < 0) return list;
  return [...rest.slice(0, at), ...block, ...rest.slice(at)];
}

/**
 * Where a block of selected images goes when moved in a series: the image it is put
 * before (`null`: at the end), or `undefined` when it cannot move that way.
 */
export function moveTarget(
  list: { id: number }[],
  selected: Set<number>,
  way: "first" | "left" | "right" | "last",
): number | null | undefined {
  const picked = list.map((item, i) => (selected.has(item.id) ? i : -1)).filter((i) => i >= 0);
  if (picked.length === 0) return undefined;
  const first = picked[0];
  const last = picked[picked.length - 1];
  switch (way) {
    case "first":
      return list.find((item) => !selected.has(item.id))?.id;
    case "left":
      return first > 0 ? list[first - 1].id : undefined;
    case "right":
      return last + 1 < list.length ? (list[last + 2]?.id ?? null) : undefined;
    case "last":
      return null;
  }
}

/** The peculiarities of a series: label on the card and explanation. */
export const SERIES_ISSUES: Record<SeriesIssue, { label: string; hint: string; repairable: boolean }> = {
  pair: { label: "nur 2 Bilder", hint: "Eine Serie aus nur zwei Bildern ist oft Zufall.", repairable: false },
  folders: { label: "mehrere Ordner", hint: "Die Bilder der Serie liegen in verschiedenen Ordnern.", repairable: false },
  cover: { label: "Titelbild fehlt", hint: "Das Titelbild fehlt oder gehört nicht zur Serie.", repairable: true },
  gaps: { label: "Lücken", hint: "Die Reihenfolge der Bilder hat Lücken oder doppelte Plätze.", repairable: true },
};
