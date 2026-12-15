import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { renameApi, undoApi } from "../api";
import { useJob } from "../hooks/useJob";
import type { CatalogJob, RenameRun, UndoEntry } from "../types";
import { describeUndo, UNDONE_EVENT } from "../undo";
import { undoEntry } from "../undoActions";

const ACTIONS: Record<string, string> = {
  edit: "Bearbeitet",
  tagging: "Tags",
  paste: "Eingefügt",
  remove: "Entfernt",
};

const when = (iso: string) =>
  new Date(iso).toLocaleString("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

/** Runs of renaming files (spec: umbenennen): kept for good, each can be taken back once. */
function RenameRuns() {
  const [runs, setRuns] = useState<RenameRun[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(() => {
    renameApi
      .runs()
      .then(setRuns)
      .catch((e: Error) => setError(e.message));
  }, []);
  const onDone = useCallback((_job: CatalogJob) => refresh(), [refresh]);
  const revert = useJob("rename-revert", onDone);
  useEffect(refresh, [refresh]);

  if (runs === null || runs.length === 0) return null;
  const result = revert.job?.status === "done" ? revert.job.result : null;
  const skipped = result && Array.isArray(result.skipped) ? (result.skipped as string[]) : [];
  return (
    <section className="flex flex-col gap-1 border-t border-neutral-800 pt-3" aria-label="Umbenennungen">
      <h3 className="text-sm font-semibold">Umbenennungen</h3>
      <p className="text-xs text-neutral-400">
        Zurücknehmen benennt jede Datei zurück, die noch ihren neuen Namen hat und deren alter Name frei ist.
      </p>
      {(error || revert.error) && <p className="text-xs text-red-300">{error ?? revert.error}</p>}
      {revert.running && <p className="text-xs text-sky-300">Benenne zurück …</p>}
      {result && (
        <p className="text-xs text-emerald-200" role="status">
          {Number(result.restored ?? 0).toLocaleString("de-DE")} Dateien zurückbenannt
          {skipped.length > 0 && `, ${skipped.length.toLocaleString("de-DE")} übersprungen (verschoben oder Name vergeben)`}.
        </p>
      )}
      <ul className="flex flex-col divide-y divide-neutral-800">
        {runs.map((run) => (
          <li key={run.id} className={`flex items-center gap-3 py-2 ${run.reverted_at ? "opacity-50" : ""}`}>
            <span className="w-24 shrink-0 text-xs text-neutral-400">{when(run.created_at)}</span>
            <span className="min-w-0 flex-1 truncate font-mono text-xs" title={run.label}>
              {run.label}
              <span className="font-sans text-neutral-400">
                {" "}
                · {run.images.toLocaleString("de-DE")} Bilder, {run.files.toLocaleString("de-DE")} Dateien
              </span>
            </span>
            {run.reverted_at ? (
              <span className="shrink-0 text-xs text-neutral-400">zurückgenommen</span>
            ) : (
              <button
                type="button"
                disabled={revert.running}
                onClick={() => revert.start(() => renameApi.revert(run.id))}
                className="shrink-0 rounded-md border border-neutral-700 px-2 py-0.5 hover:bg-neutral-800 disabled:opacity-50"
                title="Die Dateien dieses Laufs zurückbenennen"
              >
                ↶ Zurücknehmen
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function HistoryDialog({ onClose }: { onClose: () => void }) {
  const [entries, setEntries] = useState<UndoEntry[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);

  const refresh = useCallback(() => {
    undoApi
      .history()
      .then(setEntries)
      .catch((e: Error) => setMessage(e.message));
  }, []);

  useEffect(() => {
    refresh();
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    // Strg+Z or the notice took something back meanwhile
    window.addEventListener(UNDONE_EVENT, refresh);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener(UNDONE_EVENT, refresh);
      window.removeEventListener("keydown", onKey);
    };
  }, [refresh, onClose]);

  async function takeBack(entry: UndoEntry) {
    setBusy(entry.id);
    try {
      setMessage(describeUndo(await undoEntry(entry.id)));
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(null);
      refresh();
    }
  }

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Verlauf"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-2xl flex-col gap-3 overflow-y-auto rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <div className="flex items-baseline gap-3">
          <h2 className="text-base font-semibold">Verlauf</h2>
          <span className="text-xs text-neutral-400">
            Änderungen an Katalogbildern der letzten 30 Tage; Strg+Z nimmt die letzte dieses Fensters zurück.
          </span>
          <button type="button" onClick={onClose} className="ml-auto text-neutral-400 hover:text-neutral-100" aria-label="Schließen">
            ✕
          </button>
        </div>
        {message && (
          <p className="rounded-lg border border-emerald-900 bg-emerald-950/40 px-3 py-2 text-emerald-200" role="status">
            {message}
          </p>
        )}
        {entries === null ? (
          <p className="text-neutral-400">Lädt …</p>
        ) : entries.length === 0 ? (
          <p className="text-neutral-400">Noch keine Änderungen.</p>
        ) : (
          <ul className="flex flex-col divide-y divide-neutral-800" aria-label="Änderungen">
            {entries.map((entry) => (
              <li key={entry.id} className={`flex items-center gap-3 py-2 ${entry.undone_at ? "opacity-50" : ""}`}>
                <span className="w-24 shrink-0 text-xs text-neutral-400">{when(entry.created_at)}</span>
                <span className="w-20 shrink-0 text-xs text-neutral-400">{ACTIONS[entry.action] ?? entry.action}</span>
                <span className="min-w-0 flex-1 truncate" title={entry.label}>
                  {entry.label}
                  <span className="text-neutral-400"> · {entry.images} Bild{entry.images === 1 ? "" : "er"}</span>
                </span>
                {entry.undone_at ? (
                  <span className="shrink-0 text-xs text-neutral-400" title={`${entry.restored ?? 0} zurückgesetzt, ${entry.skipped ?? 0} übersprungen`}>
                    zurückgenommen
                  </span>
                ) : (
                  <button
                    type="button"
                    disabled={busy !== null}
                    onClick={() => void takeBack(entry)}
                    className="shrink-0 rounded-md border border-neutral-700 px-2 py-0.5 hover:bg-neutral-800 disabled:opacity-50"
                    title="Diese Änderung zurücknehmen (spätere Änderungen bleiben)"
                  >
                    {busy === entry.id ? "…" : "↶ Rückgängig"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        <RenameRuns />
      </div>
    </div>
  );
}

interface Props {
  /** The dialog was opened (the menu closes). */
  onOpened?: () => void;
}

/** Entry of the ⚙ menu: the history of changes that can be taken back. */
export function UndoHistoryButton({ onOpened }: Props) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  return (
    <>
      <button
        type="button"
        role="menuitem"
        onClick={() => {
          setOpen(true);
          onOpened?.();
        }}
        className="flex w-full flex-col items-start gap-0.5 rounded-md px-3 py-2 text-left hover:bg-neutral-800"
      >
        <span className="text-sm text-neutral-100">↶ Verlauf …</span>
        <span className="text-xs text-neutral-400">Änderungen zurücknehmen (Strg+Z: die letzte)</span>
      </button>
      {open && createPortal(<HistoryDialog onClose={close} />, document.body)}
    </>
  );
}
