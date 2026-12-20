import { formatCount } from "@yamm/ui";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { searchApi } from "../api";
import type { Taste } from "../types";

interface Props {
  /** Show exactly these files in the catalog. */
  onShowFiles: (paths: string[]) => void;
  /** The dialog was opened (the ⚙ menu closes). */
  onOpened?: () => void;
}

const percent = (v: number | null) => (v === null || Number.isNaN(v) ? "–" : `${Math.round(v * 100)} %`);

function TasteDialog({ taste, error, onShow, onClose }: { taste: Taste | null; error: string | null; onShow: (paths: string[]) => void; onClose: () => void }) {
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const list = (title: string, hint: string, items: Taste["rejects"], total: number) => (
    <div className="flex items-center gap-3 rounded-lg border border-neutral-800 p-3">
      <span className="min-w-0 flex-1">
        <strong className="block">{title}</strong>
        <span className="text-xs text-neutral-400">{hint}</span>
      </span>
      <button
        type="button"
        disabled={items.length === 0}
        onClick={() => {
          onShow(items.map((i) => i.path));
          onClose();
        }}
        className="rounded-md border border-violet-700 px-3 py-1.5 text-violet-100 hover:bg-violet-900/50 disabled:border-neutral-800 disabled:text-neutral-600"
      >
        {formatCount(total)} anzeigen{total > items.length ? ` (die ${formatCount(items.length)} sichersten)` : ""}
      </button>
    </div>
  );

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Geschmacksprofil"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-lg flex-col gap-3 overflow-y-auto rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Geschmacksprofil</h2>
        <p className="text-neutral-400">
          Aus deinen Bewertungen (ab 4 Sternen) und aussortierten Bildern lernt YAMM, was dir gefällt, und prüft damit
          die noch unbewerteten Bilder. Nichts wird geändert; die Treffer lassen sich ansehen und selbst bewerten.
        </p>
        {error && <p className="text-red-300">{error}</p>}
        {!taste && !error && <p className="text-neutral-400">Lernt …</p>}
        {taste && !taste.ready && (
          <p className="rounded-lg border border-amber-900 bg-amber-950/40 p-3 text-amber-100">
            Zu wenige Beispiele: {formatCount(taste.liked)} gut bewertete und {formatCount(taste.rejected)} aussortierte Bilder mit
            Inhaltsanalyse. Gebraucht werden je mindestens {formatCount(taste.needed)}.
          </p>
        )}
        {taste?.ready && (
          <>
            <p className="text-xs text-neutral-500">
              Gelernt aus {formatCount(taste.liked)} guten und {formatCount(taste.rejected)} aussortierten Bildern; {formatCount(taste.unrated)}{" "}
              unbewertete geprüft. Trefferquote an zurückgehaltenen Beispielen: {percent(taste.accuracy)} (AUC{" "}
              {percent(taste.auc)}) – je höher, desto verlässlicher.
            </p>
            {list("Wahrscheinliche Aussortierte", "Bilder, die dir sehr wahrscheinlich nicht gefallen.", taste.rejects, taste.rejects_total)}
            {list("Wahrscheinliche Favoriten", "Bilder, die dir sehr wahrscheinlich gefallen.", taste.favorites, taste.favorites_total)}
          </>
        )}
        <div className="flex justify-end pt-1">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Schließen
          </button>
        </div>
      </div>
    </div>
  );
}

/** ⚙ menu entry: learn the taste profile and show probable rejects and favourites. */
export function TasteButton({ onShowFiles, onOpened }: Props) {
  const [open, setOpen] = useState(false);
  const [taste, setTaste] = useState<Taste | null>(null);
  const [error, setError] = useState<string | null>(null);

  function start() {
    setOpen(true);
    setTaste(null);
    setError(null);
    onOpened?.();
    searchApi.taste().then(setTaste).catch((e: Error) => setError(e.message));
  }

  return (
    <>
      <button
        type="button"
        role="menuitem"
        onClick={start}
        title="Aus Bewertungen und Aussortiertem lernen, was dir gefällt, und unbewertete Bilder prüfen"
        className="flex w-full flex-col items-start gap-0.5 rounded-md px-3 py-2 text-left hover:bg-neutral-800"
      >
        <span className="text-sm text-neutral-100">♥ Geschmacksprofil …</span>
        <span className="text-xs text-neutral-400">Wahrscheinliche Favoriten und Aussortierte finden</span>
      </button>
      {open &&
        createPortal(
          <TasteDialog taste={taste} error={error} onShow={onShowFiles} onClose={() => setOpen(false)} />,
          document.body,
        )}
    </>
  );
}
