import type { Filters, SortOrder } from "../../types";
import { ALBUM_ORDER, ORDERS } from "./options.ts";

const STACK_TITLE = "An: eine Serie (Serienbilder, KI-Batch) als Stapel mit ihrem Titelbild zeigen · Aus: alle Bilder einzeln";

/** How the images are shown: series stacked or one by one, and the sort order. */
export function ViewControls({
  filters,
  onChange,
  stackTitle = STACK_TITLE,
  order = true,
}: {
  filters: Filters;
  onChange: (patch: Partial<Filters>) => void;
  /** Also the sort order (the catalog has it in the filter bar). */
  order?: boolean;
  /** Tooltip of the series toggle (what stacking means here). */
  stackTitle?: string;
}) {
  return (
    <span className="flex flex-wrap items-center gap-2">
      <button
        type="button"
        aria-pressed={filters.stackSeries}
        disabled={filters.series !== null || filters.album !== null}
        onClick={() => onChange({ stackSeries: !filters.stackSeries })}
        title={
          filters.series
            ? "Eine Serie zeigt immer alle ihre Bilder"
            : filters.album
              ? "In einem Album steht jedes Bild für sich"
              : stackTitle
        }
        className={`rounded-md border px-2 py-1 text-xs disabled:opacity-50 ${filters.stackSeries ? "border-neutral-700 text-neutral-200" : "border-sky-600 text-sky-100"} hover:bg-neutral-800`}
      >
        ▤ {filters.stackSeries ? "Serien gestapelt" : "Serien einzeln"}
      </button>
      {order && (
        <select
          value={filters.order}
          onChange={(e) => onChange({ order: e.target.value as SortOrder })}
          disabled={filters.content.trim() !== "" || filters.contentLike !== null}
          title={
            filters.content.trim() || filters.contentLike ? "Die Inhaltssuche zeigt die passendsten Bilder zuerst" : undefined
          }
          className="rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs disabled:opacity-50"
          aria-label="Sortierung"
        >
          {(filters.album ? [ALBUM_ORDER, ...ORDERS] : ORDERS).map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      )}
    </span>
  );
}
