import { HttpError } from "@yamm/ui";
import { undoApi } from "./api";
import type { UndoResult } from "./types";
import { forgetUndo, undoNewestOwn, UNDONE_EVENT } from "./undo";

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
export function undoLastOwn(): Promise<UndoResult | null> {
  return undoNewestOwn(
    undoGroup,
    (error) => error instanceof HttpError && (error.status === 404 || error.status === 409),
  );
}
