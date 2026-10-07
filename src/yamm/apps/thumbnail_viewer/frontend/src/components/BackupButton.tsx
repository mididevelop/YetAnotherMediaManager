import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { backupApi } from "../api";
import type { BackupState } from "../types";
import { BackupDialog } from "./BackupDialog";

const POLL_MS = 1500;
/** Refresh the age shown in the header now and then (scheduled backups). */
const REFRESH_MS = 5 * 60 * 1000;

/** "vor 5 min", "vor 3 h", "vor 2 Tagen". */
export function ago(iso: string, now = Date.now()): string {
  const minutes = Math.max(0, Math.round((now - Date.parse(iso)) / 60000));
  if (minutes < 60) return `vor ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `vor ${hours} h`;
  return `vor ${Math.round(hours / 24)} Tagen`;
}

/** Header button with the age of the newest backup; opens the backup dialog. */
export function BackupButton() {
  const [state, setState] = useState<BackupState | null>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    backupApi
      .state()
      .then((next) => {
        setState(next);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const running = state?.job?.status === "queued" || state?.job?.status === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setTimeout(refresh, POLL_MS);
    return () => clearTimeout(timer);
  }, [running, state, refresh]);

  function start() {
    backupApi
      .start()
      .then(refresh)
      .catch((e: Error) => setError(e.message));
  }

  const newest = state?.backups[0];
  const failed = state?.job?.status === "failed";
  const interval = state?.options.interval_hours || 24;
  const stale = !newest || Date.now() - Date.parse(newest.created) > 2 * interval * 3600 * 1000;
  const tone = failed || error
    ? "border-red-800 text-red-200 hover:bg-red-900/40"
    : stale
      ? "border-amber-700 text-amber-200 hover:bg-amber-900/40"
      : "border-neutral-700 text-neutral-200 hover:bg-neutral-800";
  const label = running
    ? "💾 Sichert …"
    : newest
      ? `💾 Gesichert ${ago(newest.created)}`
      : "💾 Keine Sicherung";

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        title={error ?? (failed ? `Letzte Sicherung fehlgeschlagen: ${state?.job?.error}` : "Datenbank-Sicherung")}
        className={`rounded-md border px-3 py-1.5 text-xs ${tone}`}
      >
        {label}
      </button>
      {/* in <body>: the header's backdrop blur would confine a fixed overlay to the header */}
      {open &&
        state &&
        createPortal(
          <BackupDialog state={state} onState={setState} onStart={start} onClose={() => setOpen(false)} />,
          document.body,
        )}
    </>
  );
}
