import type { Filters } from "../types";

interface Props {
  filters: Pick<Filters, "match" | "children" | "untagged">;
  onChange: (patch: Partial<Filters>) => void;
}

const toggle = (active: boolean) =>
  `rounded border px-1.5 py-0.5 text-[11px] ${active ? "border-sky-500 bg-sky-600/30 text-white" : "border-neutral-700 text-neutral-400 hover:bg-neutral-800"}`;

/** How the chosen tags combine (all or any, with or without sub-tags), or: only untagged images. */
export function TagMatch({ filters, onChange }: Props) {
  return (
    <span className="ml-auto flex gap-1" role="group" aria-label="Tag-Verknüpfung">
      <button
        type="button"
        className={toggle(filters.match === "all")}
        onClick={() => onChange({ match: "all" })}
        title="Bild hat alle gewählten Tags"
      >
        UND
      </button>
      <button
        type="button"
        className={toggle(filters.match === "any")}
        onClick={() => onChange({ match: "any" })}
        title="Bild hat einen der gewählten Tags"
      >
        ODER
      </button>
      <button
        type="button"
        className={toggle(filters.children)}
        aria-pressed={filters.children}
        onClick={() => onChange({ children: !filters.children })}
        title="Ein Eltern-Tag findet auch Bilder mit Unter-Tags"
      >
        +Unter
      </button>
      <button
        type="button"
        className={toggle(filters.untagged)}
        aria-pressed={filters.untagged}
        onClick={() => onChange(filters.untagged ? { untagged: false } : { untagged: true, tags: [], excludeTags: [], artists: [], works: [] })}
        title="Nur Bilder ohne Tags (hebt die Tag- und Namensauswahl auf)"
      >
        ohne
      </button>
    </span>
  );
}
