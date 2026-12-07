/** Sorting the images of a video by hand (`specs/bildvideo.md` 4.2). */

/** Most images the dialog lets you sort by hand (the server's `MAX_MANUAL`). */
export const MAX_MANUAL = 200;

/** `list` with the entry at `from` moved to position `to` (both clamped; a new array). */
export function moveItem<T>(list: readonly T[], from: number, to: number): T[] {
  const next = [...list];
  if (from < 0 || from >= next.length) return next;
  const [item] = next.splice(from, 1);
  next.splice(Math.max(0, Math.min(next.length, to)), 0, item);
  return next;
}
