import { useState } from "react";
import { catalogApi } from "../api";
import { PROTECTED_HINT, useProtectedFiles } from "../catalog";
import { useJob } from "../hooks/useJob";
import type { ExportTarget } from "../types";

interface Props {
  target: ExportTarget;
  /** e.g. "aktueller Filter" or "3 ausgewählte" – used in labels and confirmations. */
  scope: string;
  compact?: boolean;
  /** Open the menu upwards (for the bottom selection bar). */
  dropUp?: boolean;
}

const fmt = (v: unknown) => Number(v ?? 0).toLocaleString("de-DE");

/** Export tags + metadata as a JSON download or as XMP sidecars next to the images. */
export function ExportMenu({ target, scope, compact = false, dropUp = false }: Props) {
  const protectedFiles = useProtectedFiles();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const xmp = useJob("xmp-export");
  const result = xmp.job?.result ?? xmp.job?.progress;

  async function json() {
    setOpen(false);
    setError(null);
    try {
      await catalogApi.exportJson(target);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function writeXmp() {
    setOpen(false);
    const ok = window.confirm(
      `XMP-Dateien für ${scope} schreiben?\n\nNeben jedem Bild entsteht „bild.jpg.xmp“ mit Tags, Bewertung, ` +
        "Farblabels und Prompt (als Beschreibung). Vorhandene XMP-Dateien (z. B. von darktable) werden nur in diesen Feldern ergänzt.",
    );
    if (ok) xmp.start(() => catalogApi.exportXmp(target));
  }

  const status = xmp.running
    ? `XMP ${fmt(xmp.job?.progress?.written)}/${fmt(xmp.job?.progress?.total)}`
    : null;
  const summary =
    result && xmp.job?.status === "done"
      ? `Letzter XMP-Export: ${fmt(result.written)} geschrieben, ${fmt(result.failed)} Fehler` +
        (Array.isArray(result.errors) && result.errors.length ? `\n${result.errors.join("\n")}` : "")
      : undefined;

  return (
    <div className="relative text-xs">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className={`rounded-md border border-neutral-700 text-neutral-200 hover:bg-neutral-800 ${compact ? "px-2 py-1" : "px-3 py-1.5"}`}
        aria-expanded={open}
        title={error ?? xmp.error ?? summary}
      >
        {status ?? "⇩ Export"}
      </button>
      {open && (
        <div
          className={`absolute right-0 z-40 w-64 rounded-lg border border-neutral-700 bg-neutral-900 p-1 shadow-xl ${dropUp ? "bottom-full mb-1" : "mt-1"}`}
        >
          <p className="px-2 py-1 text-neutral-500">Tags und Metadaten ({scope})</p>
          <button type="button" onClick={() => void json()} className="block w-full rounded px-2 py-1.5 text-left hover:bg-neutral-800">
            Als JSON herunterladen
          </button>
          <button
            type="button"
            onClick={writeXmp}
            disabled={xmp.running || protectedFiles}
            title={protectedFiles ? PROTECTED_HINT : undefined}
            className="block w-full rounded px-2 py-1.5 text-left hover:bg-neutral-800 disabled:opacity-50"
          >
            XMP-Dateien schreiben
          </button>
        </div>
      )}
      {(error ?? xmp.error) && <span className="block max-w-60 truncate text-red-300">{error ?? xmp.error}</span>}
    </div>
  );
}
