/**
 * Keys of actions that can be taken back (`specs/rueckgaengig.md`).
 *
 * Every undoable request (edit, tags, paste, remove) carries a key of its action; the
 * parts of one large selection share it, so the server keeps them in one entry. The keys
 * of this window's own actions are kept here, newest last: Strg+Z takes back the newest
 * one of this window only, not an action of another window.
 */

/** Fired with the key (`detail`) when an undoable action of this window is done. */
export const UNDOABLE_EVENT = "yamm:undoable";
/** Fired with the result (`detail`, an `UndoResult`) when a change was taken back. */
export const UNDONE_EVENT = "yamm:undone";

const MAX_OWN = 200;
const own: string[] = [];

/** A new key for one action (no `crypto.randomUUID`: plain http in the LAN lacks it). */
export function newUndoGroup(): string {
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
}

/** `url` with the action's key as the query parameter `undo_group`. */
export function withUndoGroup(url: string, group: string): string {
  return `${url}${url.includes("?") ? "&" : "?"}undo_group=${encodeURIComponent(group)}`;
}

/** Remember the key of an action of this window and tell the page about it. */
export function announceUndoable(group: string): void {
  own.push(group);
  if (own.length > MAX_OWN) own.shift();
  window.dispatchEvent(new CustomEvent<string>(UNDOABLE_EVENT, { detail: group }));
}

/** The newest action of this window not taken back yet. */
export function lastOwnUndo(): string | undefined {
  return own.at(-1);
}

/** The action was taken back (or cannot be): Strg+Z goes on with the one before. */
export function forgetUndo(group: string): void {
  const index = own.lastIndexOf(group);
  if (index >= 0) own.splice(index, 1);
}

/** Run an undoable action under a new key; announce it once it succeeded. */
export async function undoable<T>(run: (group: string) => Promise<T>): Promise<T> {
  const group = newUndoGroup();
  const result = await run(group);
  announceUndoable(group);
  return result;
}
