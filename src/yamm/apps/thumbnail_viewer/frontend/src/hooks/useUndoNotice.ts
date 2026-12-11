import { useCallback, useEffect, useRef, useState } from "react";
import type { UndoResult } from "../types";
import { describeUndo, UNDOABLE_EVENT, UNDONE_EVENT } from "../undo";
import { undoGroup, undoLastOwn } from "../undoActions";
import type { Busy } from "./useBusy";

interface Options {
  run: Busy["run"];
  /** A change was taken back (notice, Strg+Z or the history): the data changed. */
  onUndone: () => void;
}

/**
 * The notice above the grid (`specs/rueckgaengig.md`): it offers "↶ Rückgängig" for the
 * undoable action it reports, says what taking a change back did, and Strg+Z takes back
 * the newest action of this window (not while typing).
 */
export function useUndoNotice({ run, onUndone }: Options) {
  const [notice, setNoticeText] = useState<string | null>(null);
  // the key of the undoable action the notice reports ("↶ Rückgängig" in the notice)
  const [noticeUndo, setNoticeUndo] = useState<string | null>(null);
  // an undoable action just finished; its notice follows right after
  const pendingUndo = useRef<string | null>(null);
  const setNotice = useCallback((text: string | null) => {
    setNoticeText(text);
    setNoticeUndo(text ? pendingUndo.current : null);
    pendingUndo.current = null;
  }, []);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    function onUndoable(event: Event) {
      pendingUndo.current = (event as CustomEvent<string>).detail;
      clearTimeout(timer);
      // an action without a notice must not lend its key to a later, unrelated one
      timer = setTimeout(() => (pendingUndo.current = null), 3000);
    }
    window.addEventListener(UNDOABLE_EVENT, onUndoable);
    return () => {
      clearTimeout(timer);
      window.removeEventListener(UNDOABLE_EVENT, onUndoable);
    };
  }, []);

  // taken back: show what happened
  const undone = useRef(onUndone);
  undone.current = onUndone;
  useEffect(() => {
    function listener(event: Event) {
      setNotice(describeUndo((event as CustomEvent<UndoResult>).detail));
      undone.current();
    }
    window.addEventListener(UNDONE_EVENT, listener);
    return () => window.removeEventListener(UNDONE_EVENT, listener);
  }, [setNotice]);

  // Strg+Z: the newest action of this window
  const undoLast = useRef<() => void>(() => {});
  undoLast.current = () =>
    void run(async () => {
      if (!(await undoLastOwn())) setNotice("Nichts mehr zurückzunehmen in diesem Fenster (⚙ → Verlauf zeigt alle).");
    });
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.shiftKey || event.altKey || event.key.toLowerCase() !== "z") return;
      const target = event.target as HTMLElement | null;
      if (target?.closest("input, textarea, select, [contenteditable='true']")) return;
      event.preventDefault();
      undoLast.current();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  /** Take back the action the notice reports. */
  function undoNotice() {
    if (noticeUndo) void run(async () => void (await undoGroup(noticeUndo)));
  }

  return { notice, noticeUndo, setNotice, undoNotice };
}
