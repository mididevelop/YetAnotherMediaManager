import type { Filters, SortOrder } from "../../types";
import { ALBUM_ORDER, ORDERS } from "./options.ts";

/**
 * The sort order as one row of buttons in the filter bar: one click from every order to
 * every other (an album offers its own order first).
 */
export function SortButtons({
  filters,
  onChange,
}: {
  filters: Filters;
  onChange: (patch: Partial<Filters>) => void;
}) {
  // a search by content ranks the images itself
  const ranked = filters.content.trim() !== "" || filters.contentLike !== null;
  return (
    <span
      role="group"
      aria-label="Sortierung"
      title={ranked ? "Die Inhaltssuche zeigt die passendsten Bilder zuerst" : undefined}
      className="flex items-center overflow-hidden rounded-md border border-neutral-700 text-xs"
    >
      {(filters.album ? [ALBUM_ORDER, ...ORDERS] : ORDERS).map((o) => {
        const on = !ranked && filters.order === o.value;
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            disabled={ranked}
            onClick={() => onChange({ order: o.value as SortOrder })}
            title={ranked ? undefined : o.label}
            className={`border-l border-neutral-700 px-2 py-1 first:border-l-0 disabled:opacity-50 ${
              on ? "bg-sky-700 text-white" : "bg-neutral-950 text-neutral-300 hover:bg-neutral-800"
            }`}
          >
            {o.short}
          </button>
        );
      })}
    </span>
  );
}
