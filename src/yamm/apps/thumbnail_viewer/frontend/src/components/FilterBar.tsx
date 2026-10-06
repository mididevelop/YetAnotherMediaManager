import { useEffect, useState } from "react";
import type { Filters, MissingMode, PromptPresence, SortOrder } from "../types";
import { COLOR_LABELS } from "./labels";
import { Stars } from "./Stars";

interface Props {
  filters: Filters;
  onChange: (patch: Partial<Filters>) => void;
  onReset: () => void;
}

const ORDERS: { value: SortOrder; label: string }[] = [
  { value: "taken_desc", label: "Neueste zuerst" },
  { value: "taken", label: "Älteste zuerst" },
  { value: "rating", label: "Beste Bewertung" },
  { value: "name", label: "Ordner / Name" },
];

const MISSING: { value: MissingMode; label: string }[] = [
  { value: "hide", label: "fehlende ausblenden" },
  { value: "show", label: "fehlende zeigen" },
  { value: "only", label: "nur fehlende" },
];

const PRESENCE: { value: PromptPresence; label: string }[] = [
  { value: "any", label: "mit & ohne Prompt" },
  { value: "yes", label: "nur mit Prompt" },
  { value: "no", label: "nur ohne Prompt" },
];

const SEARCH_DELAY_MS = 400;

const toggleButton = (active: boolean) =>
  `rounded-md border px-2 py-1 text-xs ${active ? "border-sky-500 bg-sky-600/30 text-white" : "border-neutral-700 text-neutral-400 hover:bg-neutral-800"}`;

export function FilterBar({ filters, onChange, onReset }: Props) {
  // the prompt search follows the input with a delay (every change reloads the images)
  const [prompt, setPrompt] = useState(filters.prompt);
  useEffect(() => setPrompt(filters.prompt), [filters.prompt]);
  useEffect(() => {
    if (prompt === filters.prompt) return;
    const timer = setTimeout(() => onChange({ prompt }), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [prompt, filters.prompt, onChange]);

  const active =
    filters.tags.length > 0 ||
    filters.minRating > 0 ||
    filters.colors.length > 0 ||
    filters.rejected ||
    filters.folder ||
    filters.missing !== "hide" ||
    filters.prompt.trim() !== "" ||
    filters.promptHash !== null ||
    filters.hasPrompt !== "any" ||
    filters.paths.length > 0 ||
    filters.takenFrom !== "" ||
    filters.takenTo !== "" ||
    filters.similarTo !== null;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="flex items-center gap-1 text-neutral-400">
          ab <Stars value={filters.minRating} onChange={(minRating) => onChange({ minRating })} />
        </span>

        <span className="flex items-center gap-1" role="group" aria-label="Farblabels">
          {COLOR_LABELS.map((c) => {
            const on = filters.colors.includes(c.id);
            return (
              <button
                key={c.id}
                type="button"
                title={c.name}
                aria-pressed={on}
                onClick={() =>
                  onChange({ colors: on ? filters.colors.filter((x) => x !== c.id) : [...filters.colors, c.id] })
                }
                className={`size-4 rounded-full ${c.className} ${on ? "ring-2 ring-white" : "opacity-40 hover:opacity-80"}`}
              />
            );
          })}
        </span>

        <span className="flex gap-1" role="group" aria-label="Tag-Verknüpfung">
          <button type="button" className={toggleButton(filters.match === "all")} onClick={() => onChange({ match: "all" })}>
            alle Tags (UND)
          </button>
          <button type="button" className={toggleButton(filters.match === "any")} onClick={() => onChange({ match: "any" })}>
            ein Tag (ODER)
          </button>
        </span>
        <button
          type="button"
          className={toggleButton(filters.children)}
          aria-pressed={filters.children}
          onClick={() => onChange({ children: !filters.children })}
          title="Ein Eltern-Tag findet auch Bilder mit Unter-Tags"
        >
          inkl. Unter-Tags
        </button>
        <button
          type="button"
          className={toggleButton(filters.rejected)}
          aria-pressed={filters.rejected}
          onClick={() => onChange({ rejected: !filters.rejected })}
        >
          abgelehnte zeigen
        </button>

        <select
          value={filters.missing}
          onChange={(e) => onChange({ missing: e.target.value as MissingMode })}
          className={`rounded-md border bg-neutral-950 px-2 py-1 text-xs ${filters.missing === "hide" ? "border-neutral-700" : "border-red-700 text-red-200"}`}
          aria-label="Fehlende Dateien"
          title="Bilder, deren Datei bei der letzten Prüfung nicht gefunden wurde"
        >
          {MISSING.map((m) => (
            <option key={m.value} value={m.value}>
              {m.label}
            </option>
          ))}
        </select>

        <span className="flex items-center gap-1 text-xs text-neutral-400" role="group" aria-label="Datum">
          <input
            type="date"
            value={filters.takenFrom}
            max={filters.takenTo || undefined}
            onChange={(e) => onChange({ takenFrom: e.target.value })}
            aria-label="Datum von"
            className={`rounded-md border bg-neutral-950 px-1.5 py-0.5 text-xs [color-scheme:dark] ${filters.takenFrom ? "border-sky-600" : "border-neutral-700"}`}
          />
          –
          <input
            type="date"
            value={filters.takenTo}
            min={filters.takenFrom || undefined}
            onChange={(e) => onChange({ takenTo: e.target.value })}
            aria-label="Datum bis"
            className={`rounded-md border bg-neutral-950 px-1.5 py-0.5 text-xs [color-scheme:dark] ${filters.takenTo ? "border-sky-600" : "border-neutral-700"}`}
          />
        </span>

        <input
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Prompt enthält …"
          aria-label="Prompt enthält"
          title='Volltextsuche in den Prompts: Wörter, "Phrase", or, -ausschließen'
          className={`w-44 rounded-md border bg-neutral-950 px-2 py-1 text-xs outline-none focus:border-sky-500 ${prompt.trim() ? "border-sky-600" : "border-neutral-700"}`}
        />
        <select
          value={filters.hasPrompt}
          onChange={(e) => onChange({ hasPrompt: e.target.value as PromptPresence })}
          className={`rounded-md border bg-neutral-950 px-2 py-1 text-xs ${filters.hasPrompt === "any" ? "border-neutral-700" : "border-sky-600"}`}
          aria-label="Prompt vorhanden"
        >
          {PRESENCE.map((m) => (
            <option key={m.value} value={m.value}>
              {m.label}
            </option>
          ))}
        </select>

        <select
          value={filters.order}
          onChange={(e) => onChange({ order: e.target.value as SortOrder })}
          className="ml-auto rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs"
          aria-label="Sortierung"
        >
          {ORDERS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        {active && (
          <button type="button" onClick={onReset} className="text-xs text-sky-400 hover:text-sky-300">
            Filter zurücksetzen
          </button>
        )}
      </div>

      {(filters.tags.length > 0 || filters.folder || filters.promptHash || filters.paths.length > 0 || filters.similarTo) && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {filters.similarTo && (
            <>
              <button
                type="button"
                onClick={() => onChange({ similarTo: null })}
                className="rounded-full bg-emerald-800/70 px-2 py-0.5 text-emerald-50 hover:bg-emerald-700"
                title="Ähnlichkeitssuche beenden"
              >
                ≈ Ähnlich zu {filters.similarTo.name} ✕
              </button>
              <label className="flex items-center gap-1.5 text-neutral-400">
                Ähnlichkeit ab
                <input
                  type="range"
                  min={0.02}
                  max={0.5}
                  step={0.01}
                  // the slider shows similarity: right = stricter (smaller distance)
                  value={0.52 - filters.maxDistance}
                  onChange={(e) => onChange({ maxDistance: Number((0.52 - Number(e.target.value)).toFixed(2)) })}
                  aria-label="Mindest-Ähnlichkeit"
                  className="w-28 accent-emerald-500"
                />
                <span className="w-9 font-mono text-neutral-300">{Math.round((1 - filters.maxDistance) * 100)} %</span>
              </label>
            </>
          )}
          {filters.paths.length > 0 && (
            <button
              type="button"
              onClick={() => onChange({ paths: [] })}
              className="rounded-full bg-amber-800/60 px-2 py-0.5 text-amber-50 hover:bg-amber-700"
              title={filters.paths.join("\n")}
            >
              Aus Duplicate Viewer ({filters.paths.length}) ✕
            </button>
          )}
          {filters.promptHash && (
            <button
              type="button"
              onClick={() => onChange({ promptHash: null, promptLabel: null })}
              className="rounded-full bg-violet-800/60 px-2 py-0.5 text-violet-50 hover:bg-violet-700"
              title="Bilder mit genau diesem Prompt – Filter entfernen"
            >
              Prompt: {filters.promptLabel ?? "…"}… ✕
            </button>
          )}
          {filters.folder && (
            <button
              type="button"
              onClick={() => onChange({ folder: null })}
              className="rounded-full bg-neutral-800 px-2 py-0.5 text-neutral-200 hover:bg-neutral-700"
              title={filters.folder}
            >
              📁 {filters.folder.split("/").pop()} ✕
            </button>
          )}
          {filters.tags.map((tag, i) => (
            <span key={tag} className="flex items-center gap-1.5">
              {i > 0 && <span className="text-neutral-500">{filters.match === "all" ? "UND" : "ODER"}</span>}
              <button
                type="button"
                onClick={() => onChange({ tags: filters.tags.filter((t) => t !== tag) })}
                className="rounded-full bg-sky-700/60 px-2 py-0.5 text-sky-50 hover:bg-sky-600"
              >
                {tag.replaceAll("|", " › ")} ✕
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
