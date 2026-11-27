import { Suspense, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { catalogsApi } from "../api";
import { reloadInto } from "../catalog";
import type { CatalogsState } from "../types";
import { KindSign } from "./KindSign";
import { lazyNamed } from "../lazyNamed";

// loaded on first use (keeps the main bundle small)
const CatalogDialog = lazyNamed(() => import("./CatalogDialog"), "CatalogDialog");

interface Props {
  state: CatalogsState;
  onState: (state: CatalogsState) => void;
}

const FALLBACK_COLOR = "#64748b";

/**
 * Header button with the catalog in use (colour dot, 🔒 for file protection); its menu
 * switches catalogs and opens the catalog dialog.
 */
export function CatalogSwitcher({ state, onState }: Props) {
  const [open, setOpen] = useState(false);
  const [dialog, setDialog] = useState<"manage" | "create" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function onClick(event: MouseEvent) {
      if (!ref.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [open]);

  async function switchTo(database: string) {
    setOpen(false);
    setError(null);
    try {
      await catalogsApi.switch(database);
      reloadInto(database);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const active = state.active;
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-2 rounded-md border border-neutral-700 px-3 py-1.5 text-sm hover:bg-neutral-800"
        title={error ?? `Katalog: ${active.name} (${active.database})`}
        aria-label="Katalog wechseln"
      >
        <span className="h-3 w-3 rounded-full" style={{ background: active.color ?? FALLBACK_COLOR }} />
        <span className="font-medium">{active.name}</span>
        <KindSign kind={active.kind} />
        {active.protect_files && <span title="Dateischutz: kein Löschen, kein XMP-Export">🔒</span>}
        <span className="text-xs text-neutral-500">▾</span>
      </button>
      {error && <p className="absolute left-0 top-full mt-1 w-72 rounded bg-red-950 px-2 py-1 text-xs text-red-200">{error}</p>}
      {open && (
        <div className="absolute left-0 z-40 mt-1 w-64 rounded-lg border border-neutral-700 bg-neutral-900 p-1 text-sm shadow-xl" role="menu">
          {state.catalogs.map((c) => (
            <button
              key={c.database}
              type="button"
              role="menuitem"
              disabled={c.active}
              onClick={() => void switchTo(c.database)}
              className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-neutral-800 disabled:cursor-default disabled:hover:bg-transparent"
            >
              <span className="h-2.5 w-2.5 rounded-full" style={{ background: c.color ?? FALLBACK_COLOR }} />
              <span className={c.active ? "font-medium text-white" : "text-neutral-200"}>{c.name}</span>
              <KindSign kind={c.kind} />
              {c.protect_files && <span>🔒</span>}
              {c.active && <span className="ml-auto text-xs text-emerald-300">aktiv</span>}
            </button>
          ))}
          {state.manageable && (
            <>
              <hr className="my-1 border-neutral-800" />
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false);
                  setDialog("create");
                }}
                className="block w-full rounded px-2 py-1.5 text-left hover:bg-neutral-800"
              >
                ＋ Neuer Katalog …
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false);
                  setDialog("manage");
                }}
                className="block w-full rounded px-2 py-1.5 text-left hover:bg-neutral-800"
              >
                Kataloge verwalten …
              </button>
            </>
          )}
        </div>
      )}
      {/* in <body>: the header's backdrop blur would confine a fixed overlay to the header */}
      {dialog &&
        createPortal(
          <Suspense fallback={null}>
            <CatalogDialog
              state={state}
              creating={dialog === "create"}
              onState={onState}
              onSwitch={(database) => void switchTo(database)}
              onClose={() => setDialog(null)}
            />
          </Suspense>,
          document.body,
        )}
    </div>
  );
}
