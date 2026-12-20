import { formatCount } from "@yamm/ui";
import { useEffect, useState } from "react";
import { promptApi } from "../api";
import { PROTECTED_HINT, useProtectedFiles } from "../catalog";
import type { OrphanTrashResult, UnlinkedPrompt } from "../types";
import { confirmDialog } from "./Dialogs";
import { LoadMore } from "./LoadMore";

const PAGE_SIZE = 100;

interface Props {
  onClose: () => void;
  /** Sidecars were moved into the trash (the prompt numbers changed). */
  onChanged?: () => void;
}

function trashedText(result: OrphanTrashResult): string {
  const failed = Object.keys(result.failed).length;
  return [
    `${formatCount(result.moved)} JSON-Datei${result.moved === 1 ? "" : "en"} in den Papierkorb verschoben (${result.trash_dir})`,
    result.vanished > 0 && `${formatCount(result.vanished)} waren schon weg`,
    failed > 0 && `${formatCount(failed)} nicht verschiebbar`,
  ]
    .filter(Boolean)
    .join(", ");
}

/** "Warum": the reason of one prompt without catalog image, in words. */
function reasonText(item: UnlinkedPrompt): string {
  switch (item.reason) {
    case "not_in_catalog":
      return `Bild ${item.image ?? ""} liegt daneben, ist aber nicht im Katalog (Ordner aufnehmen oder Bild wurde entfernt)`;
    case "folder_missing":
      return "Ordner nicht erreichbar (nicht eingebunden oder Laufwerk fehlt)";
    default:
      return `Kein Bild „${item.key}.*“ im Ordner (gelöscht, verschoben oder umbenannt)`;
  }
}

/** Lists the prompt sidecars no catalog image is linked to, with the reason. */
export function UnlinkedPrompts({ onClose, onChanged }: Props) {
  const [items, setItems] = useState<UnlinkedPrompt[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const protectedFiles = useProtectedFiles();
  // sidecars without any image among all unlinked ones (not only the loaded page)
  const [orphans, setOrphans] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);

  function countOrphans() {
    if (protectedFiles) return;
    promptApi
      .trashOrphans(null, true)
      .then((r) => setOrphans(r.orphans))
      .catch(() => setOrphans(null));
  }

  async function trash(ids: number[] | null) {
    const count = ids ? ids.length : (orphans ?? 0);
    const what = count === 1 ? "eine JSON-Datei" : `${formatCount(count)} JSON-Dateien`;
    const ok = await confirmDialog(
      `${what} ohne Bilddatei in den Papierkorb verschieben? Sie verschwinden aus den Prompts; Dateien, deren Bild nur nicht im Katalog ist, bleiben.`,
      { title: "JSON-Dateien löschen", confirmLabel: "In den Papierkorb", danger: true },
    );
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      setDone(trashedText(await promptApi.trashOrphans(ids)));
      load(0);
      countOrphans();
      onChanged?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function load(offset: number) {
    setLoading(true);
    setError(null);
    promptApi
      .unlinked(offset, PAGE_SIZE)
      .then((page) => {
        setTotal(page.total);
        setItems((current) => (offset === 0 ? page.items : [...current, ...page.items]));
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }

  useEffect(() => load(0), []);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(countOrphans, [protectedFiles]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const counts = new Map<string, number>();
  for (const item of items) counts.set(item.reason, (counts.get(item.reason) ?? 0) + 1);

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Prompts ohne Bild"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[85vh] w-full max-w-4xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <div className="flex items-center gap-3">
          <h2 className="text-base font-semibold">
            {total === null ? "Prompts ohne Bild" : `${formatCount(total)} Prompts ohne Bild`}
          </h2>
          <button type="button" onClick={onClose} className="ml-auto text-neutral-400 hover:text-neutral-100" aria-label="Schließen">
            ✕
          </button>
        </div>
        <p className="text-xs text-neutral-400">
          JSON-Dateien, zu denen kein Katalogbild passt (gleicher Name ohne Endung).
          {items.length > 0 &&
            ` Geladen: ${counts.get("no_image") ?? 0} ohne Bilddatei · ${counts.get("not_in_catalog") ?? 0} Bild nicht im Katalog · ${counts.get("folder_missing") ?? 0} Ordner nicht erreichbar.`}
        </p>
        {protectedFiles ? (
          <p className="text-xs text-neutral-500">{PROTECTED_HINT}</p>
        ) : (
          orphans !== null &&
          orphans > 0 && (
            <div>
              <button
                type="button"
                disabled={busy}
                onClick={() => void trash(null)}
                className="rounded-md border border-red-800 px-3 py-1.5 text-red-200 hover:bg-red-950 disabled:opacity-50"
              >
                🗑 {orphans === 1 ? "1 JSON-Datei" : `${formatCount(orphans)} JSON-Dateien`} ohne Bilddatei löschen
              </button>
            </div>
          )
        )}
        {done && (
          <p className="text-emerald-300" role="status">
            {done}
          </p>
        )}
        {error && <p className="text-red-300">{error}</p>}
        <ul className="flex min-h-0 flex-col divide-y divide-neutral-800 overflow-y-auto">
          {items.map((item) => (
            <li key={item.id} className="flex items-start gap-2 py-1.5">
              <div className="min-w-0 flex-1">
                <p className="break-all font-mono text-xs text-neutral-200">{item.source_path}</p>
                <p className={`text-xs ${item.reason === "not_in_catalog" ? "text-amber-300" : "text-neutral-500"}`}>
                  {reasonText(item)}
                </p>
              </div>
              {item.reason === "no_image" && !protectedFiles && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void trash([item.id])}
                  className="shrink-0 rounded px-1.5 text-neutral-500 hover:bg-red-950 hover:text-red-200 disabled:opacity-50"
                  title="Diese JSON-Datei in den Papierkorb verschieben"
                  aria-label={`${item.source_path} löschen`}
                >
                  🗑
                </button>
              )}
            </li>
          ))}
          {total !== null && (
            <li>
              <LoadMore remaining={total - items.length} pageSize={PAGE_SIZE} loading={loading} paused={error !== null} onLoad={() => load(items.length)} />
            </li>
          )}
        </ul>
      </div>
    </div>
  );
}
