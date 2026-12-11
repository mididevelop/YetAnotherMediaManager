import { useEffect, useState } from "react";
import { catalogsApi } from "../api";
import type { CatalogInfo, CatalogsState } from "../types";
import { CatalogDetail, type DetailTab } from "./catalogDialog/CatalogDetail";
import { CatalogListItem } from "./catalogDialog/CatalogListItem";
import { CreateForm } from "./catalogDialog/CreateForm";
import { promptDialog } from "./Dialogs";
import { TagTransferDialog } from "./TagTransferDialog";

interface Props {
  state: CatalogsState;
  /** Open with the form for a new catalog. */
  creating: boolean;
  onState: (state: CatalogsState) => void;
  /** Switch the server to this catalog (reloads the page). */
  onSwitch: (database: string) => void;
  onClose: () => void;
}

/**
 * Manage catalogs (each a database of its own): a list of all catalogs with their
 * active options on the left, the selected one's settings in tabs on the right
 * (rename, colour, file protection, folders, maintenance, copy tags, switch and
 * delete with a safety backup).
 */
export function CatalogDialog({ state, creating, onState, onSwitch, onClose }: Props) {
  const [showCreate, setShowCreate] = useState(creating);
  const [tagTarget, setTagTarget] = useState<{ target: CatalogInfo; source: string | null; then?: () => void } | null>(
    null,
  );
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState(state.active.database);
  const [tab, setTab] = useState<DetailTab>("general");
  const current =
    state.catalogs.find((c) => c.database === selected) ??
    state.catalogs.find((c) => c.active) ??
    state.catalogs[0];

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && !tagTarget) onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, tagTarget]);

  async function remove(catalog: CatalogInfo) {
    const answer = await promptDialog(
      `Katalog „${catalog.name}“ mit allen Tags, Bewertungen und Feldern löschen?\n\n` +
        "Die Bilddateien bleiben. Vorher wird eine Sicherung geschrieben (yamm-restore holt den Katalog " +
        "zurück).\n\nZum Bestätigen den Namen eintippen:",
      { title: "Katalog löschen", confirmLabel: "Löschen", danger: true },
    );
    if (answer !== catalog.name) return;
    setError(null);
    try {
      const next = await catalogsApi.remove(catalog.database);
      onState(next);
      setSelected(next.active.database);
      setMessage(`Katalog „${catalog.name}“ gelöscht.`);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function created(next: CatalogsState, database: string, tagsFrom: string | null, switchTo: boolean) {
    onState(next);
    setShowCreate(false);
    const catalog = next.catalogs.find((c) => c.database === database);
    setSelected(database);
    setTab("general");
    if (next.active.database === database) {
      onSwitch(database); // created with switch: reload into it
    } else if (catalog && tagsFrom) {
      setTagTarget({ target: catalog, source: tagsFrom, then: switchTo ? () => onSwitch(database) : undefined });
    } else {
      setMessage(`Katalog „${catalog?.name}“ angelegt.`);
    }
  }

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-2 text-neutral-100 sm:p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Kataloge"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-4xl flex-col gap-2 overflow-y-auto rounded-xl border border-neutral-700 bg-neutral-900 p-4 text-sm shadow-2xl"
      >
        <div className="flex items-center">
          <h2 className="text-base font-semibold">Kataloge</h2>
          {!showCreate && (
            <button
              type="button"
              onClick={() => setShowCreate(true)}
              className="ml-auto rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500"
            >
              ＋ Neuer Katalog
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className={`${showCreate ? "ml-auto" : "ml-3"} rounded-lg px-2 py-1 text-neutral-400 hover:bg-neutral-800 hover:text-white`}
            aria-label="Schließen"
            title="Schließen (Esc)"
          >
            ✕
          </button>
        </div>
        <p className="text-xs text-neutral-400">
          Jeder Katalog ist eine eigene Datenbank mit eigenen Tags, Bewertungen, Feldern und Sammlungen. Die Bilddateien,
          der Vorschau-Cache und der Papierkorb werden geteilt.
        </p>
        {showCreate && <CreateForm catalogs={state.catalogs} onCreated={created} onCancel={() => setShowCreate(false)} />}
        {message && <p className="text-emerald-300">{message}</p>}
        {error && <p className="text-red-300">{error}</p>}
        <div className="mt-2 grid min-h-[22rem] grid-cols-1 gap-3 md:grid-cols-[15rem_minmax(0,1fr)] md:gap-0">
          <ul
            className="flex flex-col gap-0.5 border-neutral-800 md:border-r md:pr-2"
            aria-label="Katalogliste"
          >
            {state.catalogs.map((catalog) => (
              <CatalogListItem
                key={catalog.database}
                catalog={catalog}
                selected={catalog.database === current?.database}
                onSelect={() => setSelected(catalog.database)}
              />
            ))}
          </ul>
          {current && (
            <div className="min-w-0 md:pl-4">
              <CatalogDetail
                key={`${current.database}-${current.name}-${current.color}`}
                catalog={current}
                tab={tab}
                onTab={setTab}
                onSaved={onState}
                onTags={() => setTagTarget({ target: current, source: null })}
                onSwitch={() => onSwitch(current.database)}
                onDelete={() => void remove(current)}
              />
            </div>
          )}
        </div>
      </div>
      {tagTarget && (
        <div onClick={(e) => e.stopPropagation()}>
          <TagTransferDialog
            target={tagTarget.target}
            catalogs={state.catalogs}
            initialSource={tagTarget.source}
            onClose={(result) => {
              const then = tagTarget.then;
              setTagTarget(null);
              if (result) {
                setMessage(
                  `${result.created.length} Tags nach „${tagTarget.target.name}“ übernommen` +
                    (result.existing ? `, ${result.existing} waren schon vorhanden.` : "."),
                );
              }
              then?.();
            }}
          />
        </div>
      )}
    </div>
  );
}
