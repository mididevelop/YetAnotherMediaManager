import { formatCount } from "@yamm/ui";
import { SERIES_ISSUES, SERIES_KINDS } from "../series";
import type { SeriesIssue, SeriesIssueCounts, SeriesKind, SeriesQuery, SeriesSort } from "../types";

interface Props {
  query: SeriesQuery;
  onChange: (patch: Partial<SeriesQuery>) => void;
  /** series matching the search, `null` while loading */
  total: number | null;
  onDetect: () => void;
  /** series per peculiarity, `null` while unknown */
  issues: SeriesIssueCounts | null;
}

const SORTS: [SeriesSort, string][] = [
  ["date", "Aufnahmedatum"],
  ["name", "Name"],
  ["size", "Anzahl Bilder"],
  ["created", "Angelegt"],
];

const fieldClass =
  "w-full rounded-md border border-neutral-700 bg-neutral-900 px-2 py-1.5 text-sm text-neutral-100 focus:border-sky-600 focus:outline-none";

/** Search, sort and kind filter of the series overview. */
export function SeriesSidebar({ query, onChange, total, onDetect, issues }: Props) {
  return (
    <div className="flex flex-col gap-4 overflow-y-auto p-4 text-sm">
      <label className="flex flex-col gap-1 text-xs uppercase tracking-wide text-neutral-400">
        Suche im Namen
        <input
          type="search"
          value={query.q}
          onChange={(e) => onChange({ q: e.target.value })}
          placeholder="Name …"
          className={`${fieldClass} normal-case tracking-normal`}
        />
      </label>
      <label className="flex flex-col gap-1 text-xs uppercase tracking-wide text-neutral-400">
        Art
        <select
          value={query.kind}
          onChange={(e) => onChange({ kind: e.target.value as SeriesKind | "" })}
          className={`${fieldClass} normal-case tracking-normal`}
        >
          <option value="">Alle</option>
          {Object.entries(SERIES_KINDS).map(([kind, label]) => (
            <option key={kind} value={kind}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-xs uppercase tracking-wide text-neutral-400">
        Auffälligkeiten
        <select
          value={query.issue}
          onChange={(e) => onChange({ issue: e.target.value as SeriesQuery["issue"] })}
          className={`${fieldClass} normal-case tracking-normal`}
        >
          <option value="">Alle Serien</option>
          <option value="any">Alle Auffälligen</option>
          {(Object.keys(SERIES_ISSUES) as SeriesIssue[]).map((issue) => (
            <option key={issue} value={issue}>
              {SERIES_ISSUES[issue].label}
              {issues ? ` (${formatCount(issues[issue])})` : ""}
            </option>
          ))}
        </select>
      </label>
      <div className="flex flex-col gap-1 text-xs uppercase tracking-wide text-neutral-400">
        Sortierung
        <select
          aria-label="Sortierung"
          value={query.sort}
          onChange={(e) => onChange({ sort: e.target.value as SeriesSort })}
          className={`${fieldClass} normal-case tracking-normal`}
        >
          {SORTS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => onChange({ descending: !query.descending })}
          className="rounded-md border border-neutral-700 px-2 py-1 text-left normal-case tracking-normal text-neutral-200 hover:bg-neutral-800"
        >
          {query.descending ? "↓ absteigend" : "↑ aufsteigend"}
        </button>
      </div>
      <p className="text-neutral-400">
        {total === null ? "lädt …" : `${formatCount(total)} ${total === 1 ? "Serie" : "Serien"}`}
      </p>
      <button
        type="button"
        onClick={onDetect}
        className="rounded-md border border-neutral-700 px-2 py-1.5 text-xs text-neutral-200 hover:bg-neutral-800"
        title="Serienbilder und KI-Batches unter allen Bildern ohne Serie finden"
      >
        ▤ Serien erkennen
      </button>
    </div>
  );
}
