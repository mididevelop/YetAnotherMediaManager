import { useEffect, useState } from "react";
import { catalogThumbnailUrl, namesApi } from "../api";
import { KIND_LABELS, parseSpellings } from "../names";
import type { CatalogName, NameExample, NameKind, NamePatch } from "../types";

const HOW: Record<NameExample["how"], { label: string; style: string }> = {
  unsure: { label: "zählt nicht", style: "text-amber-300" },
  named: { label: "im Namen", style: "text-sky-300" },
  folder: { label: "eigener Ordner", style: "text-emerald-300" },
};

const field = "rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1 text-neutral-100";

/** Edit a name and look at images with it in their path. */
export function NameDetails({
  name,
  names,
  busy,
  onChange,
  onMerge,
}: {
  name: CatalogName;
  names: CatalogName[];
  busy: boolean;
  onChange: (patch: NamePatch) => void;
  onMerge: (into: CatalogName) => void;
}) {
  const [label, setLabel] = useState(name.label);
  const [spellings, setSpellings] = useState(name.spellings.join(", "));
  const [tag, setTag] = useState(name.tag);
  const [kind, setKind] = useState<NameKind>(name.kind);
  const [series, setSeries] = useState(name.series_id);
  const [anywhere, setAnywhere] = useState(name.anywhere);
  const [examples, setExamples] = useState<NameExample[] | null>(null);

  useEffect(() => {
    let current = true;
    namesApi
      .examples(name.id)
      .then((found) => current && setExamples(found))
      .catch(() => current && setExamples([]));
    return () => {
      current = false;
    };
  }, [name]);

  const allSeries = names
    .filter((n) => n.kind === "series" && n.id !== name.id && n.state !== "ignored")
    .sort((a, b) => a.label.localeCompare(b.label, "de"));
  const alike = names
    .filter((n) => n.id !== name.id && n.kind === name.kind && n.series_id === name.series_id && n.state !== "ignored")
    .sort((a, b) => a.label.localeCompare(b.label, "de"));

  function save() {
    const patch: NamePatch = {};
    if (label.trim() !== name.label) patch.label = label.trim();
    if (spellings !== name.spellings.join(", ")) patch.spellings = parseSpellings(spellings);
    if (tag.trim() !== name.tag) patch.tag = tag.trim();
    if (kind !== name.kind) patch.kind = kind;
    if (kind === "character" && series !== null && series !== name.series_id) patch.series_id = series;
    if (anywhere !== name.anywhere) patch.anywhere = anywhere;
    if (Object.keys(patch).length > 0) onChange(patch);
  }

  return (
    <div className="flex flex-col gap-3 border-l-2 border-indigo-700 bg-neutral-900/50 p-3">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
        className="flex flex-wrap items-end gap-3 text-xs text-neutral-400"
        aria-label={`„${name.label}“ bearbeiten`}
      >
        <label className="flex flex-col gap-1">
          Name
          <input value={label} onChange={(e) => setLabel(e.target.value)} className={`${field} w-44`} />
        </label>
        <label className="flex flex-col gap-1" title="Andere Schreibweisen in Datei- und Ordnernamen, mit Komma getrennt">
          Schreibweisen
          <input value={spellings} onChange={(e) => setSpellings(e.target.value)} className={`${field} w-56`} />
        </label>
        <label className="flex flex-col gap-1">
          Art
          <select value={kind} onChange={(e) => setKind(e.target.value as NameKind)} className={field}>
            {Object.entries(KIND_LABELS).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </label>
        {kind === "character" && (
          <label className="flex flex-col gap-1">
            Serie
            <select value={series ?? ""} onChange={(e) => setSeries(Number(e.target.value) || null)} className={`${field} max-w-44`}>
              <option value="">–</option>
              {allSeries.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="flex flex-col gap-1" title="Ebenen mit „|“ trennen; leer: der übliche Tag">
          Tag
          <input value={tag} onChange={(e) => setTag(e.target.value)} className={`${field} w-60`} />
        </label>
        <label
          className="flex items-center gap-1.5 pb-1.5 text-neutral-200"
          title="Aus: zählt nur im eigenen Ordner, bei Personen auch neben dem Namen ihrer Serie"
        >
          <input type="checkbox" checked={anywhere} onChange={(e) => setAnywhere(e.target.checked)} />
          überall zählen
        </label>
        <button
          type="submit"
          disabled={busy}
          className="rounded-md border border-indigo-700 px-3 py-1 text-sm text-indigo-100 hover:bg-indigo-900/50 disabled:opacity-50"
        >
          Speichern
        </button>
        {alike.length > 0 && (
          <label className="ml-auto flex flex-col gap-1" title="Dieser Name wird eine weitere Schreibweise des gewählten">
            Gleich wie
            <select
              value=""
              disabled={busy}
              onChange={(e) => {
                const into = alike.find((n) => n.id === Number(e.target.value));
                if (into) onMerge(into);
              }}
              className={`${field} max-w-44`}
            >
              <option value="">zusammenlegen …</option>
              {alike.map((n) => (
                <option key={n.id} value={n.id}>
                  {n.label}
                </option>
              ))}
            </select>
          </label>
        )}
      </form>
      {examples === null ? (
        <p className="text-xs text-neutral-500">Lädt Beispiele …</p>
      ) : examples.length === 0 ? (
        <p className="text-xs text-neutral-500">Kein Bild mit diesem Namen im Pfad.</p>
      ) : (
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(9rem,1fr))] gap-2">
          {examples.map((e) => (
            <li key={e.image_id} className="flex flex-col gap-1 text-xs" title={e.path}>
              <img src={catalogThumbnailUrl(e.image_id)} alt="" loading="lazy" className="aspect-square w-full rounded bg-neutral-800 object-cover" />
              <span className={HOW[e.how].style}>{HOW[e.how].label}</span>
              <span className="line-clamp-3 break-all text-neutral-400">{e.path.split("/").slice(-2).join("/")}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
