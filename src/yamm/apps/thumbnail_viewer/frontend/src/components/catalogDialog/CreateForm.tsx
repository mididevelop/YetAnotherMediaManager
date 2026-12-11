import { useState } from "react";
import { catalogsApi } from "../../api";
import type { CatalogInfo, CatalogKind, CatalogsState } from "../../types";
import { KindPicker } from "./parts";

/** Form for a new catalog; tags can be copied right after it was created. */
export function CreateForm({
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
