import { DirectoryPicker } from "@yamm/ui";
import { useContext, useEffect, useState } from "react";
import { filesApi } from "../api";
import { ActiveCatalog } from "../catalog";
import type { MovePreview } from "../types";
import { promptDialog } from "./Dialogs";

const fmt = (n: number) => n.toLocaleString("de-DE");
const baseName = (path: string) => path.split("/").filter(Boolean).pop() ?? path;
const parentOf = (path: string) => path.slice(0, path.lastIndexOf("/")) || "/";

interface Props {
  /** folders or image files to move */
  sources: string[];
  /** folder the picker starts in */
  start: string | null;
  onMove: (target: string) => void;
  onClose: () => void;
}

/** What moving into the chosen folder takes along, as one line. */
function summary(preview: MovePreview): string {
  const images = preview.moves.reduce((n, m) => n + m.images, 0);
  const prompts = preview.moves.reduce((n, m) => n + m.prompts, 0);
  const sidecars = preview.moves.reduce((n, m) => n + m.sidecars.length, 0);
  const parts = [];
  if (images > 0) parts.push(images === 1 ? "1 Katalogbild" : `${fmt(images)} Katalogbilder`);
  if (prompts > 0) parts.push(prompts === 1 ? "1 Prompt" : `${fmt(prompts)} Prompts`);
  if (sidecars > 0) parts.push(`${fmt(sidecars)} Begleitdatei${sidecars === 1 ? "" : "en"} (XMP, Prompt-JSON)`);
  if (parts.length === 0) return "Nichts davon ist im Katalog.";
  return `Mit: ${parts.join(" · ")}. Tags, Bewertungen und alles andere bleiben erhalten.`;
}

/**
 * Choose the folder to move `sources` into (a folder can be created there first); the
 * server's preview names clashes before anything moves.
 */
export function MoveDialog({ sources, start, onMove, onClose }: Props) {
  const [target, setTarget] = useState<string | null>(start);
  const hidden = useContext(ActiveCatalog)?.hidden_dirs;
  const [preview, setPreview] = useState<MovePreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [treeKey, setTreeKey] = useState(0);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const already = target !== null && sources.every((s) => parentOf(s) === target);

  useEffect(() => {
    if (!target || already) return;
    let cancelled = false;
    setPreview(null);
    setError(null);
    filesApi
      .movePreview(sources, { target })
      .then((p) => !cancelled && setPreview(p))
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [sources, target, already]);

  async function newFolder() {
    if (!target) return;
    const name = await promptDialog(`Neuer Ordner in\n${target}`, { title: "Neuer Ordner", confirmLabel: "Anlegen" });
    if (!name) return;
    try {
      const created = await filesApi.createFolder(target, name);
      setTarget(created.path);
      setTreeKey((k) => k + 1);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const what = sources.length === 1 ? baseName(sources[0]) : `${fmt(sources.length)} Einträge`;
  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Verschieben"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-lg flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">„{what}“ verschieben nach …</h2>
        <div className="flex h-72 min-h-0 flex-col overflow-hidden rounded-md border border-neutral-800">
          <DirectoryPicker selected={target} onSelect={setTarget} title="Ziel" reloadKey={treeKey} hidden={hidden} />
        </div>
        <button
          type="button"
          onClick={() => void newFolder()}
          disabled={!target}
          className="self-start text-xs text-neutral-400 hover:text-neutral-200 disabled:opacity-50"
        >
          + Neuer Ordner im Ziel …
        </button>
        <div className="min-h-10 text-xs" role="status">
          {!target && <p className="text-neutral-500">Ziel im Baum auswählen.</p>}
          {already && <p className="text-neutral-500">Liegt schon in diesem Ordner – anderes Ziel auswählen.</p>}
          {target && !already && !preview && !error && <p className="text-neutral-500">prüfe …</p>}
          {preview && <p className="text-neutral-300">{summary(preview)}</p>}
          {error && <p className="text-red-300">{error}</p>}
        </div>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Abbrechen
          </button>
          <button
            type="button"
            onClick={() => target && onMove(target)}
            disabled={!preview || already}
            className="rounded-md bg-sky-700 px-3 py-1.5 font-medium text-white hover:bg-sky-600 disabled:bg-neutral-700"
          >
            Verschieben
          </button>
        </div>
      </div>
    </div>
  );
}
