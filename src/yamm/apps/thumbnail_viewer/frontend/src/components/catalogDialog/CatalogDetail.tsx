import { formatCount } from "@yamm/ui";
import { useState } from "react";
import { catalogsApi } from "../../api";
import { hasFeature } from "../../catalog";
import { kindInfo } from "../../catalogKinds";
import type { CatalogInfo, CatalogKind, CatalogsState, CatalogUpdate } from "../../types";
import { confirmDialog } from "../Dialogs";
import { FoldersTab } from "./FoldersTab";
import { GeneralTab } from "./GeneralTab";
import { MaintenanceSection } from "./MaintenanceSection";
import { FALLBACK_COLOR, KindPicker } from "./parts";

export type DetailTab = "general" | "folders" | "maintenance";

const TABS: { id: DetailTab; label: string }[] = [
  { id: "general", label: "Allgemein" },
  { id: "folders", label: "Ordner" },
  { id: "maintenance", label: "Wartung" },
];

/** The selected catalog: name, colour, switching and its settings in tabs. */
export function CatalogDetail({
  catalog,
  tab,
  onTab,
  onSaved,
  onTags,
  onSwitch,
  onDelete,
}: {
  catalog: CatalogInfo;
  tab: DetailTab;
  onTab: (tab: DetailTab) => void;
  onSaved: (state: CatalogsState) => void;
  onTags: () => void;
  onSwitch: () => void;
  onDelete: () => void;
}) {
  const [name, setName] = useState(catalog.name);
  const [color, setColor] = useState(catalog.color ?? FALLBACK_COLOR);
  const [error, setError] = useState<string | null>(null);
  const changed = name.trim() !== catalog.name || color !== (catalog.color ?? FALLBACK_COLOR);

  function save(patch: CatalogUpdate) {
    setError(null);
    catalogsApi
      .update(catalog.database, patch)
      .then(onSaved)
      .catch((e: Error) => setError(e.message));
  }

  /** Change the type; ask once before prompts disappear from view. */
  async function changeKind(kind: CatalogKind) {
    setError(null);
    if (hasFeature(catalog, "prompts") && (kind === "photo" || kind === "digital_art")) {
      try {
        const { prompts } = await catalogsApi.prompts(catalog.database);
        if (
          prompts > 0 &&
          !(await confirmDialog(
            `Der Katalog enthält ${formatCount(prompts)} Prompts. Sie bleiben gespeichert, werden aber ` +
              "nicht mehr angezeigt und neue Sidecars nicht mehr gelesen.",
            { title: `Katalogtyp „${kindInfo(kind).label}“`, confirmLabel: "Typ ändern" },
          ))
        )
          return;
      } catch (e) {
        setError((e as Error).message);
        return;
      }
    }
    save({ kind });
  }

  return (
    <section className="flex min-w-0 flex-col gap-3" aria-label={`Einstellungen ${catalog.name}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <input
          type="color"
          value={color}
          onChange={(e) => setColor(e.target.value)}
          className="h-7 w-8 cursor-pointer rounded border border-neutral-700 bg-transparent"
          aria-label="Farbe"
        />
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && changed && name.trim() && save({ name: name.trim(), color })}
          className="w-52 min-w-0 rounded border border-neutral-700 bg-neutral-950 px-2 py-0.5 text-base font-medium"
          aria-label="Name"
        />
        {changed && (
          <button
            type="button"
            onClick={() => save({ name: name.trim(), color })}
            disabled={!name.trim()}
            className="rounded bg-sky-600 px-2 py-0.5 text-xs font-medium text-white hover:bg-sky-500 disabled:bg-neutral-800"
          >
            Speichern
          </button>
        )}
        <span className="font-mono text-xs text-neutral-500">{catalog.database}</span>
        {catalog.default && (
          <span className="rounded-full border border-neutral-700 px-2 text-[11px] text-neutral-400">Standard</span>
        )}
        <span className="ml-auto">
          {catalog.active ? (
            <span className="text-xs text-emerald-300">● in Benutzung</span>
          ) : (
            <button
              type="button"
              onClick={onSwitch}
              className="rounded-lg border border-neutral-700 px-3 py-1 text-xs hover:bg-neutral-800"
            >
              Wechseln
            </button>
          )}
        </span>
      </div>
      <KindPicker value={catalog.kind} onChange={(kind) => void changeKind(kind)} />
      <div className="flex gap-1 overflow-x-auto border-b border-neutral-800" role="tablist" aria-label="Katalog-Einstellungen">
        {TABS.map(({ id, label }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => onTab(id)}
            className={`-mb-px border-b-2 px-3 py-1.5 whitespace-nowrap ${
              tab === id ? "border-sky-400 text-neutral-100" : "border-transparent text-neutral-400 hover:text-neutral-200"
            }`}
          >
            {label}
            {id === "folders" && catalog.hidden_dirs.length > 0 && (
              <span className="ml-1.5 text-xs text-neutral-500">⊘{catalog.hidden_dirs.length}</span>
            )}
          </button>
        ))}
      </div>
      <div role="tabpanel" className="pb-1">
        {tab === "general" && <GeneralTab catalog={catalog} onSave={save} onTags={onTags} onDelete={onDelete} />}
        {tab === "folders" && <FoldersTab catalog={catalog} onSave={save} />}
        {tab === "maintenance" && <MaintenanceSection catalog={catalog} onSave={save} />}
      </div>
      {error && <p className="text-xs text-red-300">{error}</p>}
    </section>
  );
}
