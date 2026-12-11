interface Props {
  /** outcome of the folder menu */
  folderNote: { text: string; failed: boolean } | null;
  onCloseFolderNote: () => void;
  notice: string | null;
  /** the notice reports an undoable action */
  undoable: boolean;
  busy: boolean;
  onUndo: () => void;
  onCloseNotice: () => void;
  error: string | null;
}

/** The notices above the grid: the folder menu's outcome, the last action's (with undo) and errors. */
export function CatalogNotices({
  folderNote,
  onCloseFolderNote,
  notice,
  undoable,
  busy,
  onUndo,
  onCloseNotice,
  error,
}: Props) {
  return (
    <>
      {folderNote && (
        <p
          className={`mb-3 flex items-center gap-3 rounded-lg border px-4 py-2 text-sm ${
            folderNote.failed
              ? "border-red-900 bg-red-950/60 text-red-200"
              : "border-emerald-900 bg-emerald-950/40 text-emerald-200"
          }`}
          role="status"
          aria-label="Ordner"
        >
          {folderNote.text}
          <button type="button" onClick={onCloseFolderNote} className="ml-auto opacity-70 hover:opacity-100" aria-label="Meldung schließen">
            ✕
          </button>
        </p>
      )}
      {notice && (
        <p className="mb-3 flex items-center gap-3 rounded-lg border border-emerald-900 bg-emerald-950/40 px-4 py-2 text-sm text-emerald-200" role="status">
          {notice}
          {undoable && (
            <button
              type="button"
              disabled={busy}
              onClick={onUndo}
              className="rounded-md border border-emerald-800 px-2 py-0.5 text-emerald-100 hover:bg-emerald-900/60 disabled:opacity-50"
              title="Diese Aktion zurücknehmen (Strg+Z)"
            >
              ↶ Rückgängig
            </button>
          )}
          <button type="button" onClick={onCloseNotice} className="ml-auto text-emerald-400 hover:text-emerald-200" aria-label="Meldung schließen">
            ✕
          </button>
        </p>
      )}
      {error && (
        <p className="mb-3 rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>
      )}
    </>
  );
}
