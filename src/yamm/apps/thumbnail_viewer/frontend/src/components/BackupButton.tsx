import { Suspense, useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { backupApi } from "../api";
import type { BackupState } from "../types";
import type { AdminStatus } from "./AdminMenu";
import { lazyNamed } from "../lazyNamed";

// loaded on first use (keeps the main bundle small)
const BackupDialog = lazyNamed(() => import("./BackupDialog"), "BackupDialog");

const POLL_MS = 1500;
/** Refresh the age shown in the menu now and then (scheduled backups). */
const REFRESH_MS = 5 * 60 * 1000;

/** "vor 5 min", "vor 3 h", "vor 2 Tagen". */
export function ago(iso: string, now = Date.now()): string {
  const minutes = Math.max(0, Math.round((now - Date.parse(iso)) / 60000));
  if (minutes < 60) return `vor ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `vor ${hours} h`;
  return `vor ${Math.round(hours / 24)} Tagen`;
}

interface Props {
  /** Reports failed / running / overdue backups (the badge on the ⚙ button). */
  onStatus?: (status: AdminStatus) => void;
  /** The dialog was opened (the menu closes). */
  onOpened?: () => void;
}

/** Entry of the ⚙ menu with the age of the newest backup; opens the backup dialog. */
export function BackupButton({ onStatus, onOpened }: Props) {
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

  const active = (job: BackupState["job"] | undefined) => job?.status === "queued" || job?.status === "running";
  const running = active(state?.job);
  // a test restore keeps the polling going, but is no backup in progress
  const polling = running || active(state?.verify_job);
  useEffect(() => {
    if (!polling) return;
    const timer = setTimeout(refresh, POLL_MS);
    return () => clearTimeout(timer);
  }, [polling, state, refresh]);

  function start() {
    backupApi
      .start()
      .then(refresh)
      .catch((e: Error) => setError(e.message));
  }

  function verify(name: string) {
    backupApi
      .verify(name)
      .then(refresh)
      .catch((e: Error) => setError(e.message));
  }

  const newest = state?.backups[0];
  const failed = state?.job?.status === "failed";
  const interval = state?.options.interval_hours || 24;
  const stale = !newest || Date.now() - Date.parse(newest.created) > 2 * interval * 3600 * 1000;
  const label = running ? "Sichert …" : newest ? `Gesichert ${ago(newest.created)}` : "Keine Sicherung";
  const title = error ?? (failed ? `Letzte Sicherung fehlgeschlagen: ${state?.job?.error}` : "Datenbank-Sicherung");
  const status: AdminStatus = failed || error ? "failed" : running ? "running" : stale ? "stale" : "ok";

  useEffect(() => onStatus?.(status), [status, onStatus]);

  function openDialog() {
    setOpen(true);
    onOpened?.();
  }

  return (
    <>
      <button
        type="button"
        role="menuitem"
        onClick={openDialog}
        title={title}
        className="flex w-full flex-col items-start gap-0.5 rounded-md px-3 py-2 text-left hover:bg-neutral-800"
      >
        <span className="text-sm text-neutral-100">💾 Datenbank-Sicherung …</span>
        <span
          className={`text-xs ${status === "failed" ? "text-red-300" : status === "stale" ? "text-amber-300" : "text-neutral-400"}`}
        >
          {failed ? "Letzte Sicherung fehlgeschlagen" : (error ?? label)}
        </span>
      </button>
      {/* in <body>: the header's backdrop blur would confine a fixed overlay to the header */}
      {open &&
        state &&
        createPortal(
          <Suspense fallback={null}>
            <BackupDialog
              state={state}
              onState={setState}
              onStart={start}
              onVerify={verify}
              onClose={() => setOpen(false)}
            />
          </Suspense>,
          document.body,
        )}
    </>
  );
}
