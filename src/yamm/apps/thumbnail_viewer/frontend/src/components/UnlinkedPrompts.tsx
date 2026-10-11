import { useEffect, useState } from "react";
import { promptApi } from "../api";
import type { UnlinkedPrompt } from "../types";
import { LoadMore } from "./LoadMore";

const PAGE_SIZE = 100;

interface Props {
  onClose: () => void;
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
export function UnlinkedPrompts({ onClose }: Props) {
  const [items, setItems] = useState<UnlinkedPrompt[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
            {total === null ? "Prompts ohne Bild" : `${total.toLocaleString("de-DE")} Prompts ohne Bild`}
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
        {error && <p className="text-red-300">{error}</p>}
        <ul className="flex min-h-0 flex-col divide-y divide-neutral-800 overflow-y-auto">
          {items.map((item) => (
            <li key={item.id} className="py-1.5">
              <p className="break-all font-mono text-xs text-neutral-200">{item.source_path}</p>
              <p className={`text-xs ${item.reason === "not_in_catalog" ? "text-amber-300" : "text-neutral-500"}`}>
                {reasonText(item)}
              </p>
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
