import { formatBytes } from "@yamm/ui";
import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { statusApi } from "../api";
import type { Status, StatusCheck, Storage } from "../types";
import type { AdminStatus } from "./AdminMenu";
import { JOBS_HASH } from "./JobsButton";

/** Look at the status again every so often, so the badge on the ⚙ button stays true. */
const REFRESH_MS = 5 * 60 * 1000;

const LEVEL: Record<StatusCheck["level"], { dot: string; text: string; label: string }> = {
  ok: { dot: "bg-emerald-400", text: "text-neutral-300", label: "in Ordnung" },
  warn: { dot: "bg-amber-400", text: "text-amber-200", label: "Hinweis" },
  error: { dot: "bg-red-500", text: "text-red-200", label: "Fehler" },
  off: { dot: "bg-neutral-600", text: "text-neutral-500", label: "nicht eingerichtet" },
};

const SUMMARY: Record<Status["level"], string> = {
  ok: "Alles in Ordnung",
  warn: "Es gibt Hinweise",
  error: "Es gibt Fehler",
};

const countFormat = new Intl.NumberFormat("de-DE");

/** Sizes of the catalogs and of the active catalog's tables, as `yamm-db status` shows them. */
function StorageDetails({ storage }: { storage: Storage }) {
  const cell = "px-2 py-0.5 text-right tabular-nums";
  return (
    <div className="mt-2 flex flex-col gap-3 text-xs text-neutral-300">
      {storage.catalogs.length > 1 && (
        <table className="w-full" aria-label="Größe der Kataloge">
          <thead className="text-neutral-500">
            <tr>
              <th className="px-2 py-0.5 text-left font-normal">Katalog</th>
              <th className={`${cell} font-normal`}>Größe</th>
            </tr>
          </thead>
          <tbody>
            {storage.catalogs.map((c) => (
              <tr key={c.database} className={c.active ? "text-neutral-100" : undefined}>
                <td className="px-2 py-0.5" title={c.database}>
                  {c.name}
                  {c.active && <span className="text-neutral-500"> (aktiv)</span>}
                </td>
                <td className={cell}>{formatBytes(c.bytes)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <table className="w-full" aria-label="Tabellen dieses Katalogs">
        <thead className="text-neutral-500">
          <tr>
            <th className="px-2 py-0.5 text-left font-normal">Tabelle</th>
            <th className={`${cell} font-normal`}>Größe</th>
            <th className={`${cell} font-normal`}>davon Indizes</th>
            <th className={`${cell} font-normal`}>Zeilen (ca.)</th>
          </tr>
        </thead>
        <tbody>
          {storage.tables.map((t) => (
            <tr key={t.name}>
              <td className="px-2 py-0.5 break-all">{t.name}</td>
              <td className={cell}>{formatBytes(t.total_bytes)}</td>
              <td className={cell}>{formatBytes(t.index_bytes)}</td>
              <td className={cell}>{countFormat.format(t.rows)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function StatusDialog({
  status,
  loading,
  onRefresh,
  onClose,
}: {
  status: Status;
  loading: boolean;
  onRefresh: () => void;
  onClose: () => void;
}) {
  const [sizesOpen, setSizesOpen] = useState(false);
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Status"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-2xl flex-col gap-4 overflow-y-auto rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <div className="flex items-baseline gap-3">
          <h2 className="text-base font-semibold">Status</h2>
          <span className={`${LEVEL[status.level].text}`}>{SUMMARY[status.level]}</span>
          <span className="ml-auto text-xs text-neutral-500">
            YAMM {status.version} · Katalog {status.catalog}
          </span>
        </div>
        <ul className="flex flex-col divide-y divide-neutral-800">
          {status.checks.map((check) => (
            <li key={check.key} className="flex items-start gap-3 py-2" data-level={check.level}>
              <span
                className={`mt-1.5 size-2.5 shrink-0 rounded-full ${LEVEL[check.level].dot}`}
                role="img"
                aria-label={LEVEL[check.level].label}
                title={LEVEL[check.level].label}
              />
              <div className="min-w-0 flex-1">
                <div className="text-neutral-100">{check.label}</div>
                <div className={`text-xs break-words ${LEVEL[check.level].text}`}>{check.detail}</div>
                {check.key === "size" && sizesOpen && status.storage && <StorageDetails storage={status.storage} />}
              </div>
              {check.key === "size" && status.storage && (
                <button
                  type="button"
                  onClick={() => setSizesOpen(!sizesOpen)}
                  aria-expanded={sizesOpen}
                  className="shrink-0 self-start rounded border border-neutral-700 px-2 py-0.5 text-xs text-neutral-300 hover:bg-neutral-800"
                >
                  {sizesOpen ? "▾ Details" : "▸ Details"}
                </button>
              )}
              {check.key === "jobs" && (
                <a
                  href={JOBS_HASH}
                  onClick={onClose}
                  className="ml-auto shrink-0 self-center rounded border border-neutral-700 px-2 py-0.5 text-xs text-neutral-300 hover:bg-neutral-800"
                >
                  Details …
                </a>
              )}
            </li>
          ))}
        </ul>
        <div className="flex items-center justify-between gap-3">
          <span className="text-xs text-neutral-500">
            Geprüft {new Date(status.checked_at).toLocaleTimeString("de-DE", { timeStyle: "short" })}
          </span>
          <span className="flex gap-2">
            <button
              type="button"
              onClick={onRefresh}
              disabled={loading}
              className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800 disabled:opacity-40"
            >
              {loading ? "Prüft …" : "Neu prüfen"}
            </button>
            <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
              Schließen
            </button>
          </span>
        </div>
      </div>
    </div>
  );
}

interface Props {
  /** Reports the overall level (the badge on the ⚙ button). */
  onStatus?: (status: AdminStatus) => void;
  /** The dialog was opened (the menu closes). */
  onOpened?: () => void;
}

/** Entry of the ⚙ menu with the overall state of the installation; opens the status page. */
export function StatusButton({ onStatus, onOpened }: Props) {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);

  const refresh = useCallback(() => {
    setLoading(true);
    statusApi
      .get()
      .then((next) => {
        setStatus(next);
        setError(null);
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const level = error ? "error" : (status?.level ?? "ok");
  const badge: AdminStatus = level === "error" ? "failed" : level === "warn" ? "stale" : "ok";
  useEffect(() => onStatus?.(badge), [badge, onStatus]);

  const problems = status?.checks.filter((c) => c.level === "warn" || c.level === "error") ?? [];
  const line = error ?? (status ? (problems.length ? problems.map((c) => c.label).join(", ") : SUMMARY.ok) : "Prüft …");

  return (
    <>
      <button
        type="button"
        role="menuitem"
        onClick={() => {
          setOpen(true);
          onOpened?.();
          refresh();
        }}
        title={error ?? "Datenbank, Sicherung, Upscale-Agent, Jobs und freier Platz"}
        className="flex w-full flex-col items-start gap-0.5 rounded-md px-3 py-2 text-left hover:bg-neutral-800"
      >
        <span className="text-sm text-neutral-100">🩺 Status …</span>
        <span
          className={`max-w-full truncate text-xs ${badge === "failed" ? "text-red-300" : badge === "stale" ? "text-amber-300" : "text-neutral-400"}`}
        >
          {line}
        </span>
      </button>
      {open &&
        status &&
        createPortal(
          <StatusDialog status={status} loading={loading} onRefresh={refresh} onClose={() => setOpen(false)} />,
          document.body,
        )}
    </>
  );
}
