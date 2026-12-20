import { formatCount } from "@yamm/ui";
import { useState } from "react";
import { catalogApi } from "../api";
import { PROTECTED_HINT, useProtectedFiles } from "../catalog";
import { useJob } from "../hooks/useJob";
import type { ExportTarget } from "../types";
import { confirmDialog } from "./Dialogs";

interface Props {
  target: ExportTarget;
  /** e.g. "aktueller Filter" or "3 ausgewählte" – used in labels and confirmations. */
  scope: string;
  compact?: boolean;
  /** Open the menu upwards (for the bottom selection bar). */
  dropUp?: boolean;
  /** Shown inside the ⚙ menu: the two entries directly, no menu of its own. */
  menu?: boolean;
  /** An entry was chosen (the ⚙ menu closes). */
  onChosen?: () => void;
}


/** Export tags + metadata as a JSON download or as XMP sidecars next to the images. */
export function ExportMenu({ target, scope, compact = false, dropUp = false, menu = false, onChosen }: Props) {
  const protectedFiles = useProtectedFiles();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const xmp = useJob("xmp-export");
  const result = xmp.job?.result ?? xmp.job?.progress;

  async function json() {
    setOpen(false);
    onChosen?.();
    setError(null);
    try {
      await catalogApi.exportJson(target);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function writeXmp() {
    setOpen(false);
    onChosen?.();
    const ok = await confirmDialog(
      `XMP-Dateien für ${scope} schreiben?\n\nNeben jedem Bild entsteht „bild.jpg.xmp“ mit Tags, Bewertung, ` +
        "Farblabels und Prompt (als Beschreibung). Vorhandene XMP-Dateien (z. B. von darktable) werden nur in diesen Feldern ergänzt.",
      { title: "XMP schreiben", confirmLabel: "Schreiben" },
    );
    if (ok) xmp.start(() => catalogApi.exportXmp(target));
  }

  const status = xmp.running
    ? `XMP ${formatCount(xmp.job?.progress?.written)}/${formatCount(xmp.job?.progress?.total)}`
    : null;
  const summary =
    result && xmp.job?.status === "done"
      ? `Letzter XMP-Export: ${formatCount(result.written)} geschrieben, ${formatCount(result.failed)} Fehler` +
        (Array.isArray(result.errors) && result.errors.length ? `\n${result.errors.join("\n")}` : "")
      : undefined;

  if (menu) {
    const entry = "flex w-full flex-col items-start gap-0.5 rounded-md px-3 py-2 text-left hover:bg-neutral-800";
    return (
      <div role="group" aria-label="Export" className="flex flex-col">
        <p className="px-3 pt-1 text-xs text-neutral-500">⇩ Export – {scope}</p>
        <button type="button" role="menuitem" onClick={() => void json()} className={entry}>
          <span className="text-sm text-neutral-100">Als JSON herunterladen</span>
        </button>
        <button
          type="button"
          role="menuitem"
          onClick={() => void writeXmp()}
          disabled={xmp.running || protectedFiles}
          title={protectedFiles ? PROTECTED_HINT : undefined}
          className={`${entry} disabled:opacity-50 disabled:hover:bg-transparent`}
        >
          <span className="text-sm text-neutral-100">XMP-Dateien schreiben</span>
          {(status ?? summary) && (
            <span className="text-xs whitespace-pre-line text-neutral-400">{status ?? summary}</span>
          )}
        </button>
        {(error ?? xmp.error) && <p className="px-3 text-xs text-red-300">{error ?? xmp.error}</p>}
      </div>
    );
  }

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
            onClick={() => void writeXmp()}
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
