import { useEffect, useState } from "react";
import { catalogsApi, dbMaintenanceApi } from "../api";
import type { CatalogInfo, CatalogsState, CatalogUpdate } from "../types";
import { TagTransferDialog } from "./TagTransferDialog";
import { promptDialog } from "./Dialogs";

interface Props {
  state: CatalogsState;
  /** Open with the form for a new catalog. */
  creating: boolean;
  onState: (state: CatalogsState) => void;
  /** Switch the server to this catalog (reloads the page). */
  onSwitch: (database: string) => void;
  onClose: () => void;
}

const FALLBACK_COLOR = "#64748b";

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" }) : "–";
}

/** Schedule of the catalog's database maintenance, its last run and starting one now. */
function MaintenanceRow({ catalog, onSave }: { catalog: CatalogInfo; onSave: (patch: CatalogUpdate) => void }) {
  const [days, setDays] = useState(String(catalog.maintenance_days));
  const [started, setStarted] = useState<string | null>(null);
  const result = catalog.maintenance_result;

  function start() {
    setStarted("startet …");
    dbMaintenanceApi
      .start(catalog.database)
      .then(() => setStarted("läuft (⟳ Jobs)"))
      .catch((e: Error) => setStarted(e.message));
  }

  return (
    <div
      className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-neutral-400"
      aria-label={`Wartung ${catalog.name}`}
    >
      <label
        className="flex items-center gap-1.5"
        title="Datenbank-Wartung: Embeddings entfernter Bilder löschen, VACUUM und ANALYZE aller Tabellen (0: nur von Hand)"
      >
        🧹 Wartung alle
        <input
          type="number"
          min={0}
          max={365}
          value={days}
          onChange={(e) => setDays(e.target.value)}
          onBlur={() => {
            const value = Number.parseInt(days, 10);
            if (Number.isInteger(value) && value >= 0 && value <= 365 && value !== catalog.maintenance_days)
              onSave({ maintenance_days: value });
            else setDays(String(catalog.maintenance_days));
          }}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
          className="w-12 rounded border border-neutral-700 bg-neutral-950 px-1 py-0.5 text-neutral-100"
          aria-label="Wartung alle … Tage"
        />
        Tage ab
        <select
          value={catalog.maintenance_hour}
          onChange={(e) => onSave({ maintenance_hour: Number(e.target.value) })}
          disabled={catalog.maintenance_days === 0}
          className="rounded border border-neutral-700 bg-neutral-950 px-1 py-0.5 text-neutral-100 disabled:text-neutral-500"
          aria-label="Wartung ab Uhrzeit"
        >
          {Array.from({ length: 24 }, (_, hour) => (
            <option key={hour} value={hour}>
              {String(hour).padStart(2, "0")}:00
            </option>
          ))}
        </select>
        Uhr
      </label>
      <span
        title={
          result
            ? `${result.tables} Tabellen in ${Math.round(result.seconds)} s, ${result.pruned_embeddings} verwaiste Embeddings gelöscht` +
              (result.pruned_removed_files ? `, ${result.pruned_removed_files} Einträge verschwundener Dateien vergessen` : "") +
              (result.reindexed?.length ? `, Index neu aufgebaut: ${result.reindexed.join(", ")}` : "")
            : undefined
        }
      >
        zuletzt {when(catalog.maintenance_at)}
        {result && result.pruned_embeddings > 0 && ` (${result.pruned_embeddings} Embeddings gelöscht)`}
      </span>
      {catalog.maintenance_next && <span>nächste ab {when(catalog.maintenance_next)}</span>}
      {started ? (
        <span className="text-sky-300">{started}</span>
      ) : (
        <button type="button" onClick={start} className="text-sky-300 hover:underline">
          Jetzt warten
        </button>
      )}
    </div>
  );
}

/** The folders the catalog's folder view hides; each can be shown again. */
function HiddenDirsRow({ catalog, onSave }: { catalog: CatalogInfo; onSave: (patch: CatalogUpdate) => void }) {
  if (catalog.hidden_dirs.length === 0) return null;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-neutral-400">
      <span title="In der Ordneransicht dieses Katalogs nicht gezeigt (samt Unterordnern); ein- und ausblenden auch direkt im Ordnerbaum">
        ⊘ Ausgeblendete Ordner:
      </span>
      {catalog.hidden_dirs.map((path) => (
        <span key={path} className="flex items-center gap-1 rounded bg-neutral-800 py-0.5 pr-1 pl-2 font-mono">
          {path}
          <button
            type="button"
            onClick={() => onSave({ hidden_dirs: catalog.hidden_dirs.filter((h) => h !== path) })}
            className="rounded px-1 text-neutral-500 hover:bg-neutral-700 hover:text-neutral-100"
            title="Wieder einblenden"
            aria-label={`${path} einblenden`}
          >
            ×
          </button>
        </span>
      ))}
    </div>
  );
}

/** One catalog: name, colour, options, maintenance, hidden folders; tags, switching and deleting. */
function CatalogRow({
  catalog,
  onSaved,
  onTags,
  onSwitch,
  onDelete,
}: {
  catalog: CatalogInfo;
  onSaved: (state: CatalogsState) => void;
  onTags: () => void;
  onSwitch: () => void;
  onDelete: () => void;
}) {
  const [name, setName] = useState(catalog.name);
  const [color, setColor] = useState(catalog.color ?? FALLBACK_COLOR);
  const [error, setError] = useState<string | null>(null);
  const [limit, setLimit] = useState(String(catalog.folder_limit));
  const changed = name.trim() !== catalog.name || color !== (catalog.color ?? FALLBACK_COLOR);

  function save(patch: CatalogUpdate) {
    setError(null);
    catalogsApi
      .update(catalog.database, patch)
      .then(onSaved)
      .catch((e: Error) => setError(e.message));
  }

  return (
    <li className="rounded-lg border border-neutral-800 px-2 py-1.5" aria-label={`Katalog ${catalog.name}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        <input
          type="color"
          value={color}
          onChange={(e) => setColor(e.target.value)}
          className="h-6 w-7 cursor-pointer rounded border border-neutral-700 bg-transparent"
          aria-label="Farbe"
        />
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="w-44 rounded border border-neutral-700 bg-neutral-950 px-2 py-0.5 text-sm"
          aria-label="Name"
        />
        {changed && (
          <button
            type="button"
            onClick={() => save({ name: name.trim(), color })}
            className="rounded bg-sky-600 px-2 py-0.5 font-medium text-white hover:bg-sky-500"
          >
            Speichern
          </button>
        )}
        <span className="font-mono text-neutral-500">{catalog.database}</span>
        {catalog.default && <span className="text-neutral-500">Standard</span>}
        <label className="flex items-center gap-1.5" title="Kein XMP-Export und kein Löschen in den Papierkorb">
          <input
            type="checkbox"
            checked={catalog.protect_files}
            onChange={(e) => save({ protect_files: e.target.checked })}
          />
          🔒 Dateischutz
        </label>
        <label
          className="flex items-center gap-1.5"
          title="In der Ordneransicht nummerierte Ordner (NN_name) auf eine Höchstzahl Bilder je Ordner aufteilen"
        >
          <input
            type="checkbox"
            checked={catalog.folder_split}
            onChange={(e) => save({ folder_split: e.target.checked })}
          />
          ⇶ Ordner aufteilen
        </label>
        <label
          className="flex items-center gap-1.5"
          title="Ein überwachter Ordner namens „hotfolder“ entpackt Zips und sortiert die Bilder in die nummerierten Ordner daneben"
        >
          <input
            type="checkbox"
            checked={catalog.hotfolder}
            onChange={(e) => save({ hotfolder: e.target.checked })}
          />
          📥 Hotfolder
        </label>
        <label className="flex items-center gap-1.5" title="Höchstzahl Bilder je nummeriertem Ordner (Hotfolder, Ordner aufteilen)">
          <input
            type="number"
            min={1}
            value={limit}
            onChange={(e) => setLimit(e.target.value)}
            onBlur={() => {
              const value = Number.parseInt(limit, 10);
              if (Number.isInteger(value) && value >= 1 && value !== catalog.folder_limit) save({ folder_limit: value });
              else setLimit(String(catalog.folder_limit));
            }}
            onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
            className="w-16 rounded border border-neutral-700 bg-neutral-950 px-1 py-0.5"
            aria-label="Bilder je Ordner"
          />
          je Ordner
        </label>
        <button type="button" onClick={onTags} className="text-sky-300 hover:underline">
          Tags übernehmen …
        </button>
        {catalog.active ? (
          <span className="ml-auto text-emerald-300">● in Benutzung</span>
        ) : (
          <>
            <button type="button" onClick={onSwitch} className="ml-auto text-sky-300 hover:underline">
              Wechseln
            </button>
            {!catalog.default && (
              <button type="button" onClick={onDelete} className="text-red-300 hover:underline">
                Löschen …
              </button>
            )}
          </>
        )}
      </div>
      <MaintenanceRow catalog={catalog} onSave={save} />
      <HiddenDirsRow catalog={catalog} onSave={save} />
      {error && <p className="mt-1 text-xs text-red-300">{error}</p>}
    </li>
  );
}

/** Form for a new catalog; tags can be copied right after it was created. */
function CreateForm({
  catalogs,
  onCreated,
  onCancel,
}: {
  catalogs: CatalogInfo[];
  onCreated: (state: CatalogsState, database: string, tagsFrom: string | null, switchTo: boolean) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [protect, setProtect] = useState(false);
  const [embeddingsFrom, setEmbeddingsFrom] = useState("");
  const [tagsFrom, setTagsFrom] = useState("");
  const [switchTo, setSwitchTo] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function create() {
    setBusy(true);
    setError(null);
    try {
      const before = new Set(catalogs.map((c) => c.database));
      // switching reloads the page: when tags are copied first, switch afterwards
      const next = await catalogsApi.create({
        name: name.trim(),
        protect_files: protect,
        embeddings_from: embeddingsFrom || null,
        switch: switchTo && !tagsFrom,
      });
      const created = next.catalogs.find((c) => !before.has(c.database));
      onCreated(next, created?.database ?? next.active.database, tagsFrom || null, switchTo);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  const select = (value: string, onChange: (v: string) => void, label: string) => (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1"
      aria-label={label}
    >
      <option value="">– keine –</option>
      {catalogs.map((c) => (
        <option key={c.database} value={c.database}>
          {c.name}
        </option>
      ))}
    </select>
  );

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void create();
      }}
      className="grid grid-cols-1 gap-2 rounded-lg border border-sky-900 bg-sky-950/30 p-3 text-xs md:grid-cols-[auto_1fr_auto_1fr] md:items-center"
      aria-label="Neuer Katalog"
    >
      <span className="text-sm font-medium">Neuer Katalog</span>
      <input
        autoFocus
        value={name}
        onChange={(e) => setName(e.target.value)}
        placeholder="Name, z. B. Privat, Arbeit, Test"
        className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-sm md:col-span-3"
        aria-label="Name des neuen Katalogs"
      />
      <span>Tags übernehmen von</span>
      {select(tagsFrom, setTagsFrom, "Tags übernehmen von")}
      <span title="Die Duplikat-Merkmale gleicher Dateien müssen dann nicht neu berechnet werden">
        Embeddings kopieren von
      </span>
      {select(embeddingsFrom, setEmbeddingsFrom, "Embeddings kopieren von")}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 md:col-span-4">
        <label className="flex items-center gap-2" title="Für Testkataloge, deren Bilder auch in anderen Katalogen liegen: kein XMP-Export, kein Löschen in den Papierkorb">
          <input type="checkbox" checked={protect} onChange={(e) => setProtect(e.target.checked)} />
          🔒 Dateischutz (für Testkataloge)
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={switchTo} onChange={(e) => setSwitchTo(e.target.checked)} />
          Danach zu diesem Katalog wechseln
        </label>
        {error && <p className="text-red-300">{error}</p>}
        <button type="button" onClick={onCancel} className="ml-auto rounded-lg border border-neutral-700 px-3 py-1 text-sm hover:bg-neutral-800">
          Abbrechen
        </button>
        <button
          type="submit"
          disabled={busy || !name.trim()}
          className="rounded-lg bg-sky-600 px-3 py-1 text-sm font-medium text-white hover:bg-sky-500 disabled:bg-neutral-800 disabled:text-neutral-500"
        >
          {busy ? "Legt an …" : "Anlegen"}
        </button>
      </div>
    </form>
  );
}

/**
 * Manage catalogs (each a database of its own): create, rename, colour, file
 * protection, copy tags, switch and delete (with a safety backup).
 */
export function CatalogDialog({ state, creating, onState, onSwitch, onClose }: Props) {
  const [showCreate, setShowCreate] = useState(creating);
  const [tagTarget, setTagTarget] = useState<{ target: CatalogInfo; source: string | null; then?: () => void } | null>(
    null,
  );
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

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
      onState(await catalogsApi.remove(catalog.database));
      setMessage(`Katalog „${catalog.name}“ gelöscht.`);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function created(next: CatalogsState, database: string, tagsFrom: string | null, switchTo: boolean) {
    onState(next);
    setShowCreate(false);
    const catalog = next.catalogs.find((c) => c.database === database);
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
        <ul className="flex flex-col gap-1.5">
          {state.catalogs.map((catalog) => (
            <CatalogRow
              key={`${catalog.database}-${catalog.name}-${catalog.color}`}
              catalog={catalog}
              onSaved={onState}
              onTags={() => setTagTarget({ target: catalog, source: null })}
              onSwitch={() => onSwitch(catalog.database)}
              onDelete={() => void remove(catalog)}
            />
          ))}
        </ul>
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
