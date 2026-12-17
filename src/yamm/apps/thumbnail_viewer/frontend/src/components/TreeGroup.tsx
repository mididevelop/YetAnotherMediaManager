import type { ReactNode } from "react";

interface Props {
  /** "A" or "Co – Cz" */
  label: string;
  /** name of the level the group belongs to (for screen readers) */
  parent: string;
  /** entries in the group */
  count: number;
  /** images of the entries (with what lies below them) */
  total: number;
  open: boolean;
  onToggle: () => void;
  /** left padding of the row in px */
  indent: number;
  /** entries chosen in the filter (shown as a dot while closed) */
  chosen?: number;
  /** entries excluded in the filter */
  excluded?: number;
  /** the entries, shown while open */
  children: ReactNode;
}

/**
 * A letter group of a long tree level (spec: baum-gruppen): a row that opens and closes
 * the entries below it. It has no checkbox: a group is neither a tag nor a folder.
 */
export function TreeGroup({ label, parent, count, total, open, onToggle, indent, chosen = 0, excluded = 0, children }: Props) {
  const marks = [chosen > 0 ? `${chosen} gewählt` : "", excluded > 0 ? `${excluded} ausgeschlossen` : ""]
    .filter(Boolean)
    .join(", ");
  return (
    <li>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        aria-label={`Gruppe ${label} ${parent ? `unter ${parent}` : "auf oberster Ebene"}, ${count} Einträge`}
        className="flex w-full items-center gap-1 rounded-md py-1 pr-2 text-left text-sm text-neutral-400 hover:bg-neutral-800"
        style={{ paddingLeft: indent }}
      >
        <span className="w-5 shrink-0 text-center text-xs text-neutral-500">{open ? "▾" : "▸"}</span>
        <span className="truncate font-semibold">{label}</span>
        <span className="shrink-0 text-xs text-neutral-600">{count}</span>
        {!open && marks && (
          <span className="shrink-0 text-[10px]" title={marks}>
            {chosen > 0 && <span className="text-sky-400">●</span>}
            {excluded > 0 && <span className="text-red-400">●</span>}
          </span>
        )}
        <span className="ml-auto shrink-0 font-mono text-xs text-neutral-500">{total}</span>
      </button>
      {open && <ul>{children}</ul>}
    </li>
  );
}
