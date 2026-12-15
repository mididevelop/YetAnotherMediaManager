import { useState } from "react";
import type { NameLevel, NameRule } from "../types";

const LEVELS: { value: NameLevel; label: string }[] = [
  { value: "", label: "–" },
  { value: "artist", label: "Artist" },
  { value: "series", label: "Serie" },
  { value: "character", label: "Person" },
  { value: "known", label: "Serie oder Person" },
];
/** Folder levels that can be set here. */
const DEPTH = 4;

const describeLevels = (levels: NameLevel[]) =>
  levels.map((level) => LEVELS.find((l) => l.value === level)?.label).join(", ");

const field = "rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1 text-neutral-100";

/** Which folders are named after artists, series and characters, level by level. */
export function NameRules({
  rules,
  suggested,
  busy,
  onSave,
}: {
  rules: NameRule[];
  suggested: NameRule[];
  busy: boolean;
  onSave: (rules: { dir: string; levels: NameLevel[] }[]) => void;
}) {
  const [draft, setDraft] = useState<NameRule[]>(rules.length > 0 ? rules : suggested);

  const change = (index: number, patch: Partial<NameRule>) =>
    setDraft(draft.map((rule, i) => (i === index ? { ...rule, ...patch } : rule)));

  function setLevel(index: number, level: number, value: NameLevel) {
    const levels = Array.from({ length: DEPTH }, (_, i) => draft[index]!.levels[i] ?? "");
    levels[level] = value;
    change(index, { levels });
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSave(draft.filter((r) => r.dir.trim()).map(({ dir, levels }) => ({ dir: dir.trim(), levels })));
      }}
      className="flex flex-col gap-3 rounded-lg border border-neutral-800 bg-neutral-900/50 p-3 text-sm"
      aria-label="Ordnerregeln"
    >
      <p className="text-xs text-neutral-400">
        Nach wem sind die Ordner benannt? Ebene 1 sind die Ordner direkt unter dem angegebenen Ordner. Beispiel:{" "}
        <code>…/anime/A-E/borderlands/maya</code> → Ebene 1 „–“, Ebene 2 „Serie“, Ebene 3 „Person“. „Serie oder Person“ passt, wo beides gemischt liegt
        (<code>…/artists/aki/tifa</code> neben <code>…/artists/aki/overwatch/mercy</code>): Der Ordner zählt als die bekannte
        Serie oder Person dieses Namens, neue Namen schlägt diese Ebene nicht vor. Ordner, die mit „_“ anfangen
        oder nur sortieren (misc, videos, Nummern), werden übergangen.
      </p>
      {rules.length === 0 && suggested.length > 0 && (
        <p className="text-xs text-sky-300">Passende Ordner gefunden und unten eingetragen.</p>
      )}
      {suggested
        .filter((s) => !draft.some((rule) => rule.dir.trim() === s.dir))
        .map((s) => (
          <button
            key={s.dir}
            type="button"
            onClick={() => setDraft([...draft.filter((rule) => rule.dir.trim()), s])}
            title={s.examples.join("\n")}
            className="self-start rounded-md border border-sky-800 px-3 py-1 text-left text-xs text-sky-200 hover:bg-sky-900/40"
          >
            + Vorschlag: <code>{s.dir}</code> ({describeLevels(s.levels)})
          </button>
        ))}
      {draft.map((rule, index) => (
        <div key={index} className="flex flex-col gap-1.5 border-b border-neutral-800 pb-3">
          <div className="flex flex-wrap items-center gap-2">
            <input
              value={rule.dir}
              onChange={(e) => change(index, { dir: e.target.value })}
              placeholder="/mnt/d/media/artists"
              aria-label={`Ordner ${index + 1}`}
              className={`${field} min-w-64 flex-1 font-mono text-xs`}
            />
            {Array.from({ length: DEPTH }, (_, level) => (
              <label key={level} className="flex items-center gap-1 text-xs text-neutral-400">
                Ebene {level + 1}
                <select
                  value={rule.levels[level] ?? ""}
                  onChange={(e) => setLevel(index, level, e.target.value as NameLevel)}
                  className={field}
                >
                  {LEVELS.map((l) => (
                    <option key={l.value} value={l.value}>
                      {l.label}
                    </option>
                  ))}
                </select>
              </label>
            ))}
            <button
              type="button"
              onClick={() => setDraft(draft.filter((_, i) => i !== index))}
              className="px-1 text-neutral-400 hover:text-white"
              aria-label={`Ordner ${index + 1} entfernen`}
              title="Regel entfernen"
            >
              ✕
            </button>
          </div>
          {rule.examples.length > 0 && (
            <p className="truncate text-xs text-neutral-500" title={rule.examples.join("\n")}>
              z. B. {rule.examples.join(" · ")}
            </p>
          )}
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setDraft([...draft, { dir: "", levels: [""], examples: [] }])}
          className="rounded-md border border-neutral-700 px-3 py-1 text-neutral-200 hover:bg-neutral-800"
        >
          + Ordner
        </button>
        <button
          type="submit"
          disabled={busy}
          className="rounded-md border border-indigo-700 px-3 py-1 text-indigo-100 hover:bg-indigo-900/50 disabled:opacity-50"
        >
          Speichern und Namen suchen
        </button>
      </div>
    </form>
  );
}
