import { formatCount } from "@yamm/ui";
import { useContext, useEffect, useState } from "react";
import { filesApi } from "../api";
import { ActiveCatalog } from "../catalog";
import type { SplitPreview, SplitRequest } from "../types";
import { baseName } from "../paths";

const images = (n: number) => (n === 1 ? "1 Bild" : `${formatCount(n)} Bilder`);

interface Props {
  parent: string;
  onStart: (body: SplitRequest) => void;
  onClose: () => void;
}

/**
 * Split the numbered folders (`NN_name`) of `parent` at a limit of images each: the
 * overflow and the last folders fill the gaps, new folders count on. The server's
 * preview shows every folder before and after.
 */
export function SplitDialog({ parent, onStart, onClose }: Props) {
  // default: the catalog's images per folder (Kataloge verwalten …)
  const catalogLimit = useContext(ActiveCatalog)?.folder_limit ?? 2500;
  const [limitText, setLimitText] = useState(() => String(catalogLimit));
  const [name, setName] = useState("");
  const [hotfolder, setHotfolder] = useState("");
  const [deleteEmpty, setDeleteEmpty] = useState(false);
  // the preview with the request it belongs to: an older one is shown dimmed meanwhile
  const [shown, setShown] = useState<{ key: string; preview: SplitPreview } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const limit = Number.parseInt(limitText, 10);
  const valid = Number.isInteger(limit) && limit >= 1;
  const body: SplitRequest = {
    parent,
    limit: valid ? limit : 1,
    name: name.trim() || null,
    hotfolder: hotfolder || null,
    delete_empty: deleteEmpty,
  };

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // ask again a moment after the last change (typing the limit or the name)
  const key = JSON.stringify({ ...body, delete_empty: false });
  useEffect(() => {
    if (!valid) return;
    let cancelled = false;
    setError(null);
    const timer = setTimeout(() => {
      filesApi
        .splitPreview(JSON.parse(key) as SplitRequest)
        .then((p) => !cancelled && setShown({ key, preview: p }))
        .catch((e: Error) => !cancelled && setError(e.message));
    }, 400);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [key, valid]);

  const preview = shown?.preview ?? null;
  const stale = shown?.key !== key;
  const emptied = preview?.folders.filter((f) => !f.new && f.after === 0) ?? [];
  const blocked = emptied.filter((f) => f.others > 0);
  const created = preview?.folders.filter((f) => f.new).length ?? 0;

  function start() {
    onStart(body);
  }

  const input = "rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 outline-none focus:border-sky-500";
  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Ordner aufteilen"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Ordner aufteilen</h2>
        <p className="text-neutral-400">
          Die nummerierten Ordner in <span className="font-mono text-neutral-300">{baseName(parent)}</span> bekommen
          höchstens so viele Bilder: volle Ordner geben ihre letzten Bilder (nach Name) ab, Lücken füllen sich damit
          und mit Bildern aus den letzten Ordnern. Was übrig bleibt, kommt in neue Ordner mit der nächsten Nummer.
          Begleitdateien und gleichnamige Bilder ziehen mit um.
        </p>
        <div className="grid grid-cols-[auto_1fr] items-center gap-x-3 gap-y-2">
          <label htmlFor="split-limit" className="text-neutral-300">
            Bilder je Ordner
          </label>
          <input
            id="split-limit"
            type="number"
            min={1}
            value={limitText}
            onChange={(e) => setLimitText(e.target.value)}
            className={`${input} w-28`}
          />
          <label htmlFor="split-name" className="text-neutral-300">
            Name neuer Ordner
          </label>
          <span className="flex items-center gap-1 font-mono text-xs">
            NN_
            <input
              id="split-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={preview?.name ?? ""}
              className={`${input} flex-1 font-sans text-sm`}
            />
          </span>
          <label htmlFor="split-hot" className="text-neutral-300">
            Hotfolder
          </label>
          <select id="split-hot" value={hotfolder} onChange={(e) => setHotfolder(e.target.value)} className={input}>
            <option value="">keiner</option>
            {preview?.numbered.map((path) => (
              <option key={path} value={path}>
                {baseName(path)}
              </option>
            ))}
          </select>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto rounded-md border border-neutral-800">
          {!preview && !error && <p className="p-3 text-xs text-neutral-500">prüfe …</p>}
          {preview && (
            <table className={`text-xs ${stale ? "opacity-50" : ""}`} aria-label="Vorschau" aria-busy={stale}>
              <tbody>
                {preview.folders.map((f) => (
                  <tr key={f.path} className="border-b border-neutral-800 last:border-0">
                    <td className="px-3 py-1 font-mono text-neutral-300">{baseName(f.path)}</td>
                    <td className="px-3 py-1 text-right text-neutral-500">{f.new ? "–" : formatCount(f.before)}</td>
                    <td className="px-1 py-1 text-neutral-600">→</td>
                    <td className={`px-3 py-1 text-right ${f.after === f.before ? "text-neutral-500" : "text-neutral-100"}`}>
                      {formatCount(f.after)}
                    </td>
                    <td className="px-3 py-1 text-neutral-400">
                      {f.new && <span className="text-sky-300">neu</span>}
                      {!f.new && f.after === 0 && (
                        <span className="text-amber-300">leer{f.others > 0 && ` · ${formatCount(f.others)} andere Dateien bleiben`}</span>
                      )}
                    </td>
                  </tr>
                ))}
                {hotfolder && (
                  <tr>
                    <td className="px-3 py-1 font-mono text-neutral-500">{baseName(hotfolder)}</td>
                    <td colSpan={4} className="px-3 py-1 text-neutral-500">
                      Hotfolder – bleibt, wie er ist
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          )}
        </div>
        <div className="text-xs" role="status">
          {error && <p className="text-red-300">{error}</p>}
          {!error && preview && !stale && (
            <p className="text-neutral-300">
              {preview.images === 0
                ? "Schon aufgeteilt – nichts zu verschieben."
                : `${images(preview.images)} ${preview.images === 1 ? "wird" : "werden"} verschoben` +
                  (created > 0 ? ` · ${formatCount(created)} neue Ordner` : "") +
                  (emptied.length > 0 ? ` · ${formatCount(emptied.length)} Ordner werden leer` : "") +
                  ". Tags, Bewertungen und Prompts bleiben erhalten."}
            </p>
          )}
        </div>
        {emptied.length > 0 && (
          <label className="flex items-start gap-2 text-neutral-300">
            <input
              type="checkbox"
              checked={deleteEmpty}
              onChange={(e) => setDeleteEmpty(e.target.checked)}
              className="mt-0.5 size-4 accent-sky-500"
            />
            <span>
              Leer gewordene Ordner löschen ({formatCount(emptied.length)})
              {blocked.length > 0 && (
                <span className="block text-xs text-neutral-500">
                  {formatCount(blocked.length)} davon bleiben, weil noch andere Dateien darin liegen.
                </span>
              )}
            </span>
          </label>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Abbrechen
          </button>
          <button
            type="button"
            onClick={start}
            disabled={!valid || !preview || stale || error !== null || preview.images === 0}
            className="rounded-md bg-sky-700 px-3 py-1.5 font-medium text-white hover:bg-sky-600 disabled:bg-neutral-700"
          >
            Aufteilen
          </button>
        </div>
      </div>
    </div>
  );
}
