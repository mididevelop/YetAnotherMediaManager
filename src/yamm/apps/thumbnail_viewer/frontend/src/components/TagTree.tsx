import { useMemo, useState } from "react";
import type { Tag } from "../types";

interface Props {
  tags: Tag[];
  selected: string[];
  onToggle: (path: string) => void;
}

/** Hierarchical tag list with checkboxes, hierarchical counts and a quick filter. */
export function TagTree({ tags, selected, onToggle }: Props) {
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set());

  const children = useMemo(() => {
    const map = new Map<number | null, Tag[]>();
    for (const tag of tags) map.set(tag.parent_id, [...(map.get(tag.parent_id) ?? []), tag]);
    return map;
  }, [tags]);

  const needle = query.trim().toLocaleLowerCase("de");
  const matches = (tag: Tag) => !needle || tag.path.toLocaleLowerCase("de").includes(needle);
  const visible = (tag: Tag): boolean =>
    matches(tag) || (children.get(tag.id) ?? []).some(visible);

  function toggleCollapse(id: number) {
    setCollapsed((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function render(tag: Tag) {
    if (!visible(tag)) return null;
    const kids = children.get(tag.id) ?? [];
    const open = needle !== "" || !collapsed.has(tag.id);
    const checked = selected.includes(tag.path);
    return (
      <li key={tag.id}>
        <div
          className={`flex items-center gap-1 rounded-md pr-2 text-sm ${checked ? "bg-sky-600/25 text-white" : "text-neutral-300 hover:bg-neutral-800"}`}
          style={{ paddingLeft: `${tag.depth * 14 + 4}px` }}
        >
          <button
            type="button"
            onClick={() => toggleCollapse(tag.id)}
            disabled={!kids.length}
            className="flex size-5 shrink-0 items-center justify-center text-neutral-500 hover:text-neutral-200 disabled:invisible"
            aria-label={open ? "Zuklappen" : "Aufklappen"}
          >
            <span className={`inline-block transition-transform ${open ? "rotate-90" : ""}`}>▸</span>
          </button>
          <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 py-1" title={tag.path}>
            <input
              type="checkbox"
              checked={checked}
              onChange={() => onToggle(tag.path)}
              className="size-3.5 shrink-0 accent-sky-500"
            />
            <span className={`truncate ${tag.total === 0 ? "text-neutral-500" : ""}`}>{tag.name}</span>
            <span className="ml-auto shrink-0 font-mono text-xs text-neutral-500">{tag.total}</span>
          </label>
        </div>
        {open && kids.length > 0 && <ul>{kids.map(render)}</ul>}
      </li>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="px-3 pb-2">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Tags filtern …"
          className="w-full rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-sm outline-none focus:border-sky-500"
        />
      </div>
      <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {(children.get(null) ?? []).map(render)}
        {tags.length === 0 && (
          <li className="p-2 text-sm text-neutral-500">Keine Tags – Katalog mit Darktable abgleichen.</li>
        )}
      </ul>
    </div>
  );
}
