import { type ReactNode, useEffect, useState } from "react";
import { catalogsApi, dbMaintenanceApi } from "../api";
import { hasFeature } from "../catalog";
import { CATALOG_KINDS, kindInfo } from "../catalogKinds";
import type { CatalogInfo, CatalogKind, CatalogsState, CatalogUpdate } from "../types";
import { KindSign } from "./KindSign";
import { TagTransferDialog } from "./TagTransferDialog";
import { confirmDialog, promptDialog } from "./Dialogs";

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

type DetailTab = "general" | "folders" | "maintenance";

const TABS: { id: DetailTab; label: string }[] = [
  { id: "general", label: "Allgemein" },
  { id: "folders", label: "Ordner" },
  { id: "maintenance", label: "Wartung" },
];

/** A titled group of settings inside a tab. */
function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2" aria-label={title}>
      <h4 className="text-[11px] font-semibold tracking-wider text-neutral-500 uppercase">{title}</h4>
      {children}
    </section>
  );
}

/** A checkbox with its label and a short explanation below. */
function Toggle({
  checked,
  onChange,
  label,
  hint,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  hint: string;
}) {
  return (
    <label className="flex items-start gap-2">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-0.5" />
      <span>
        {label}
        <span className="block text-xs text-neutral-500">{hint}</span>
      </span>
    </label>
  );
}

/** The three catalog types as buttons, with a line on what the chosen one shows and hides. */
function KindPicker({ value, onChange }: { value: CatalogKind; onChange: (kind: CatalogKind) => void }) {
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Katalogtyp">
        <span className="mr-1 text-xs text-neutral-400">Katalogtyp</span>
        {CATALOG_KINDS.map(({ kind, label, symbol }) => (
          <button
            key={kind}
            type="button"
            aria-pressed={value === kind}
            onClick={() => value !== kind && onChange(kind)}
            className={`rounded-md border px-2.5 py-1 text-xs ${
              value === kind
                ? "border-sky-500 bg-sky-600/30 text-white"
                : "border-neutral-700 text-neutral-300 hover:bg-neutral-800"
            }`}
          >
            {symbol && <span className="mr-1">{symbol}</span>}
            {label}
          </button>
        ))}
      </div>
      <p className="text-xs text-neutral-500">{kindInfo(value).hint}</p>
    </div>
  );
}

/** Schedule of the catalog's database maintenance, its last run and starting one now. */
function MaintenanceSection({ catalog, onSave }: { catalog: CatalogInfo; onSave: (patch: CatalogUpdate) => void }) {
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
    <Section title="Datenbank-Wartung">
      <p className="text-xs text-neutral-500">
        Löscht Embeddings entfernter Bilder, räumt die Tabellen auf (VACUUM, ANALYZE) und baut Indizes neu auf. 0 Tage:
        nur von Hand.
      </p>
      <label className="flex flex-wrap items-center gap-1.5" aria-label={`Wartung ${catalog.name}`}>
        alle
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
          className="w-14 rounded border border-neutral-700 bg-neutral-950 px-1 py-0.5 text-neutral-100"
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
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs text-neutral-400">
        <dt>zuletzt</dt>
        <dd
          title={
            result
              ? `${result.tables} Tabellen in ${Math.round(result.seconds)} s, ${result.pruned_embeddings} verwaiste Embeddings gelöscht` +
                (result.pruned_removed_files ? `, ${result.pruned_removed_files} Einträge verschwundener Dateien vergessen` : "") +
                (result.reindexed?.length ? `, Index neu aufgebaut: ${result.reindexed.join(", ")}` : "")
              : undefined
          }
        >
          {when(catalog.maintenance_at)}
          {result && result.pruned_embeddings > 0 && ` (${result.pruned_embeddings} Embeddings gelöscht)`}
        </dd>
        <dt>nächste</dt>
        <dd>{catalog.maintenance_next ? `ab ${when(catalog.maintenance_next)}` : "nur von Hand"}</dd>
      </dl>
      <div>
        {started ? (
          <span className="text-xs text-sky-300">{started}</span>
        ) : (
          <button
            type="button"
            onClick={start}
            className="rounded-lg border border-neutral-700 px-3 py-1 text-xs hover:bg-neutral-800"
          >
            Jetzt warten
          </button>
        )}
      </div>
    </Section>
  );
}

/** Numbered folders (splitting, hotfolder, images per folder) and the folders the folder view hides. */
function FoldersTab({ catalog, onSave }: { catalog: CatalogInfo; onSave: (patch: CatalogUpdate) => void }) {
  const [limit, setLimit] = useState(String(catalog.folder_limit));
  const limitUsed = catalog.folder_split || catalog.hotfolder;
  const offered = hasFeature(catalog, "folder_split");
  const stored = [catalog.folder_split && "⇶ Ordner aufteilen", catalog.hotfolder && "📥 Hotfolder"].filter(Boolean);
  return (
    <div className="grid grid-cols-1 gap-x-6 gap-y-5 md:grid-cols-2">
      <Section title="Nummerierte Ordner">
        {!offered ? (
          <>
            <p className="text-xs text-neutral-500">
              Der Katalogtyp „{kindInfo(catalog.kind).label}“ teilt keine Ordner auf und hat keinen Hotfolder.
            </p>
            {stored.length > 0 && (
              <p className="text-xs text-amber-300">
                {stored.join(", ")}: Bleibt gespeichert, wirkt in diesem Katalogtyp nicht.
              </p>
            )}
          </>
        ) : (
          <>
            <Toggle
              checked={catalog.folder_split}
              onChange={(folder_split) => onSave({ folder_split })}
              label="⇶ Ordner aufteilen"
              hint="Nummerierte Ordner (NN_name) in der Ordneransicht auf eine Höchstzahl Bilder aufteilen"
            />
            <Toggle
              checked={catalog.hotfolder}
              onChange={(hotfolder) => onSave({ hotfolder })}
              label="📥 Hotfolder"
              hint="Ein überwachter Ordner „hotfolder“ entpackt Zips und sortiert die Bilder in die nummerierten Ordner daneben"
            />
            <label
              className={`flex items-center gap-1.5 pl-6 ${limitUsed ? "" : "text-neutral-500"}`}
              title="Höchstzahl Bilder je nummeriertem Ordner (Hotfolder, Ordner aufteilen)"
            >
              <input
                type="number"
                min={1}
                value={limit}
                onChange={(e) => setLimit(e.target.value)}
                onBlur={() => {
                  const value = Number.parseInt(limit, 10);
                  if (Number.isInteger(value) && value >= 1 && value !== catalog.folder_limit) onSave({ folder_limit: value });
                  else setLimit(String(catalog.folder_limit));
                }}
                onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                className="w-20 rounded border border-neutral-700 bg-neutral-950 px-1 py-0.5 text-neutral-100"
                aria-label="Bilder je Ordner"
              />
              Bilder je Ordner
            </label>
          </>
        )}
      </Section>
      <Section title="Ausgeblendete Ordner">
        <p className="text-xs text-neutral-500">
          In der Ordneransicht dieses Katalogs nicht gezeigt (samt Unterordnern). Ein- und ausblenden geht auch direkt im
          Ordnerbaum.
        </p>
        {catalog.hidden_dirs.length === 0 ? (
          <p className="text-xs text-neutral-500">Keine.</p>
        ) : (
          <ul className="flex flex-wrap gap-1.5 text-xs">
            {catalog.hidden_dirs.map((path) => (
              <li key={path} className="flex items-center gap-1 rounded bg-neutral-800 py-0.5 pr-1 pl-2 font-mono">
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
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Varianten-Ordner">
        <p className="text-xs text-neutral-500">
          Der Duplikat-Scan meldet Bilder in diesen Ordnern (samt Unterordnern) nicht untereinander, nur Kopien anderswo.
          Markieren geht in der Ordneransicht und im Menü „📁 Ordner ▾“ des Katalogs.
        </p>
        {catalog.variant_dirs.length === 0 ? (
          <p className="text-xs text-neutral-500">Keine.</p>
        ) : (
          <ul className="flex flex-wrap gap-1.5 text-xs">
            {catalog.variant_dirs.map((path) => (
              <li key={path} className="flex items-center gap-1 rounded bg-neutral-800 py-0.5 pr-1 pl-2 font-mono">
                {path}
                <button
                  type="button"
                  onClick={() => onSave({ variant_dirs: catalog.variant_dirs.filter((v) => v !== path) })}
                  className="rounded px-1 text-neutral-500 hover:bg-neutral-700 hover:text-neutral-100"
                  title="Bilder darin wieder untereinander vergleichen"
                  aria-label={`${path} als Varianten-Ordner aufheben`}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}

/** File protection, copying tags and deleting the catalog. */
function GeneralTab({
  catalog,
  onSave,
  onTags,
  onDelete,
}: {
  catalog: CatalogInfo;
  onSave: (patch: CatalogUpdate) => void;
  onTags: () => void;
  onDelete: () => void;
}) {
  return (
    <div className="flex flex-col gap-5">
      <div className="grid grid-cols-1 gap-x-6 gap-y-5 md:grid-cols-2">
        <Section title="Dateien">
          <Toggle
            checked={catalog.protect_files}
            onChange={(protect_files) => onSave({ protect_files })}
            label="🔒 Dateischutz"
            hint="Kein XMP-Export und kein Löschen in den Papierkorb (für Kataloge, deren Bilder auch in anderen liegen)"
          />
        </Section>
        <Section title="Tags">
          <p className="text-xs text-neutral-500">Tags aus einem anderen Katalog übernehmen, wahlweise und additiv.</p>
          <div>
            <button
              type="button"
              onClick={onTags}
              className="rounded-lg border border-neutral-700 px-3 py-1 text-xs hover:bg-neutral-800"
            >
              Tags übernehmen …
            </button>
          </div>
        </Section>
      </div>
      {catalog.default || catalog.active ? (
        <p className="text-xs text-neutral-500">
          {catalog.default
            ? "Der Standardkatalog kann nicht gelöscht werden."
            : "Der Katalog ist in Benutzung und kann erst nach einem Wechsel gelöscht werden."}
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-red-900/70 px-3 py-2">
          <div className="min-w-0 flex-1">
            <div className="font-medium">Katalog löschen</div>
            <div className="text-xs text-neutral-500">
              Entfernt die Datenbank <span className="font-mono">{catalog.database}</span> nach einer Sicherung. Die
              Bilddateien bleiben.
            </div>
          </div>
          <button
            type="button"
            onClick={onDelete}
            className="rounded-lg border border-red-900 px-3 py-1 text-xs text-red-300 hover:bg-red-950"
          >
            Löschen …
          </button>
        </div>
      )}
    </div>
  );
}

/** Short summary of a catalog in the list: its active options and the next maintenance. */
function CatalogListItem({
  catalog,
  selected,
  onSelect,
}: {
  catalog: CatalogInfo;
  selected: boolean;
  onSelect: () => void;
}) {
  const hidden = catalog.hidden_dirs.length;
  // switched on but not offered by the type: not shown as an active option
  const splits = hasFeature(catalog, "folder_split");
  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        aria-pressed={selected}
        aria-label={`Katalog ${catalog.name}`}
        className={`grid w-full grid-cols-[0.75rem_1fr_auto] items-center gap-x-2.5 gap-y-0.5 rounded-lg border px-2 py-1.5 text-left ${
          selected ? "border-neutral-700 bg-neutral-800" : "border-transparent hover:bg-neutral-800/60"
        }`}
      >
        <span className="h-3 w-3 rounded-sm" style={{ background: catalog.color ?? FALLBACK_COLOR }} />
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="truncate">{catalog.name}</span>
          <KindSign kind={catalog.kind} />
        </span>
        {catalog.active ? (
          <span className="h-2 w-2 rounded-full bg-emerald-400" title="in Benutzung" />
        ) : (
          <span />
        )}
        <span className="col-start-2 col-end-4 flex gap-1.5 text-[11px] text-neutral-500">
          {catalog.protect_files && <span title="Dateischutz">🔒</span>}
          {catalog.folder_split && splits && <span title="Ordner aufteilen">⇶</span>}
          {catalog.hotfolder && splits && <span title="Hotfolder">📥</span>}
          {hidden > 0 && <span title={`${hidden} ausgeblendete Ordner`}>⊘{hidden}</span>}
          {catalog.maintenance_next && (
            <span className="ml-auto" title={`nächste Wartung ab ${when(catalog.maintenance_next)}`}>
              🧹 {new Date(catalog.maintenance_next).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" })}
            </span>
          )}
        </span>
      </button>
    </li>
  );
}

/** The selected catalog: name, colour, switching and its settings in tabs. */
function CatalogDetail({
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
    if (hasFeature(catalog, "prompts") && kind === "photo") {
      try {
        const { prompts } = await catalogsApi.prompts(catalog.database);
        if (
          prompts > 0 &&
          !(await confirmDialog(
            `Der Katalog enthält ${prompts.toLocaleString("de-DE")} Prompts. Sie bleiben gespeichert, werden aber ` +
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
  const [kind, setKind] = useState<CatalogKind>("mixed");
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
        kind,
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
      <div className="md:col-span-4">
        <KindPicker value={kind} onChange={setKind} />
      </div>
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
