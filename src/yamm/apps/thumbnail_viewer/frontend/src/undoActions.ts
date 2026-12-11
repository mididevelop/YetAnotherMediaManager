import { HttpError } from "@yamm/ui";
import { undoApi } from "./api";
import type { UndoResult } from "./types";
import { forgetUndo, lastOwnUndo, UNDONE_EVENT } from "./undo";

/** German summary of what taking a change back did. */
export function describeUndo(result: UndoResult): string {
  const what = result.action === "remove" ? "zurück in den Katalog geholt" : "zurückgesetzt";
  const done = `Rückgängig: ${result.restored} Bild${result.restored === 1 ? "" : "er"} ${what}`;
  if (!result.skipped) return `${done}.`;
  const why = result.action === "remove" ? "inzwischen wieder im Katalog" : "inzwischen erneut geändert";
  return `${done}, ${result.skipped} ${why} und übersprungen.`;
}

function announce(result: UndoResult): UndoResult {
  window.dispatchEvent(new CustomEvent<UndoResult>(UNDONE_EVENT, { detail: result }));
  return result;
}

/** Take back the action of this window with key `group`. */
export async function undoGroup(group: string): Promise<UndoResult> {
  try {
    return announce(await undoApi.undoGroup(group));
  } finally {
    forgetUndo(group); // taken back, or nothing left to take back
  }
}

/** Take back entry `id` of the history. */
export async function undoEntry(id: number): Promise<UndoResult> {
  return announce(await undoApi.undo(id));
}

/**
 * Take back the newest action of this window (Strg+Z); `null`: there is none left.
 *
 * Actions that changed nothing (no entry, 404) or were taken back in the history
 * already (409) are passed over.
 */
export async function undoLastOwn(): Promise<UndoResult | null> {
  for (let group = lastOwnUndo(); group; group = lastOwnUndo()) {
    try {
      return await undoGroup(group);
    } catch (error) {
      const passOver = error instanceof HttpError && (error.status === 404 || error.status === 409);
      if (!passOver) throw error;
    }
  }
  return null;
}
