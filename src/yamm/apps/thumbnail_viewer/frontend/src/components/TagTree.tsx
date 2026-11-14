import { useMemo, useState, type FormEvent } from "react";
import type { Tag } from "../types";

interface Props {
  tags: Tag[];
  selected: string[];
  onToggle: (path: string) => void;
  /** without `onCreate`, `onRename` and `onDelete` the tree only chooses tags */
  onCreate?: (path: string) => Promise<boolean>;
  onRename?: (tag: Tag, name: string) => Promise<boolean>;
  onDelete?: (tag: Tag) => void;
}

/**
 * Hierarchical tag list with checkboxes, hierarchical counts and a quick filter.
 * Every tag can be renamed and deleted (if the handlers are given); tags created in YAMM
 * are marked (●).
 */
export function TagTree({ tags, selected, onToggle, onCreate, onRename, onDelete }: Props) {
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set());
  const [creating, setCreating] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: number; name: string } | null>(null);

  async function submitCreate(event: FormEvent) {
    event.preventDefault();
    if (creating?.trim() && onCreate && (await onCreate(creating.trim()))) setCreating(null);
  }

  async function submitRename(event: FormEvent, tag: Tag) {
    event.preventDefault();
    if (!editing?.name.trim()) return;
    if (editing.name.trim() === tag.name || (onRename && (await onRename(tag, editing.name.trim())))) setEditing(null);
  }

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
          className={`group/tag flex items-center gap-1 rounded-md pr-2 text-sm ${checked ? "bg-sky-600/25 text-white" : "text-neutral-300 hover:bg-neutral-800"}`}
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
          {editing?.id === tag.id ? (
            <form onSubmit={(e) => void submitRename(e, tag)} className="flex min-w-0 flex-1 py-0.5">
              <input
                autoFocus
                value={editing.name}
                onChange={(e) => setEditing({ id: tag.id, name: e.target.value })}
                onKeyDown={(e) => e.key === "Escape" && setEditing(null)}
                onBlur={() => setEditing(null)}
                className="min-w-0 flex-1 rounded border border-sky-500 bg-neutral-950 px-1.5 py-0.5 text-sm outline-none"
                aria-label={`${tag.path} umbenennen`}
              />
            </form>
          ) : (
            <>
              <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 py-1" title={tag.path}>
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => onToggle(tag.path)}
                  className="size-3.5 shrink-0 accent-sky-500"
                />
                <span className={`truncate ${tag.total === 0 ? "text-neutral-500" : ""}`}>{tag.name}</span>
                {tag.user_created && (
                  <span className="shrink-0 text-[10px] text-emerald-400" title="in YAMM angelegt">
                    ●
                  </span>
                )}
              </label>
              {(onRename || onDelete) && (
                <span className="hidden shrink-0 gap-1 text-xs text-neutral-400 group-hover/tag:flex">
                  {onRename && (
                    <button
                      type="button"
                      onClick={() => setEditing({ id: tag.id, name: tag.name })}
                      className="hover:text-white"
                      title="Umbenennen"
                    >
                      ✎
                    </button>
                  )}
                  {onDelete && (
                    <button type="button" onClick={() => onDelete(tag)} className="hover:text-red-400" title="Löschen">
                      🗑
                    </button>
                  )}
                </span>
              )}
              <span className="ml-1 shrink-0 font-mono text-xs text-neutral-500">{tag.total}</span>
            </>
          )}
        </div>
        {open && kids.length > 0 && <ul>{kids.map(render)}</ul>}
      </li>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex gap-2 px-3 pb-2">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Tags filtern …"
          className="min-w-0 flex-1 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-sm outline-none focus:border-sky-500"
        />
        {onCreate && (
          <button
            type="button"
            onClick={() => setCreating(creating === null ? (query.trim() ? query.trim() : "") : null)}
            className="shrink-0 rounded-md border border-neutral-700 px-2 text-sm text-neutral-300 hover:bg-neutral-800"
            title="Neuen Tag anlegen"
          >
            + Tag
          </button>
        )}
      </div>
      {creating !== null && (
        <form onSubmit={(e) => void submitCreate(e)} className="px-3 pb-2">
          <input
            autoFocus
            value={creating}
            onChange={(e) => setCreating(e.target.value)}
            onKeyDown={(e) => e.key === "Escape" && setCreating(null)}
            placeholder="Name, Ebenen mit | trennen (Urlaub|2025)"
            className="w-full rounded-md border border-emerald-600 bg-neutral-950 px-2 py-1 text-sm outline-none"
            aria-label="Neuer Tag"
          />
          <p className="pt-1 text-xs text-neutral-500">Enter legt an · Esc bricht ab</p>
        </form>
      )}
      <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {(children.get(null) ?? []).map(render)}
        {tags.length === 0 && (
          <li className="p-2 text-sm text-neutral-500">
            {onCreate ? "Keine Tags – Katalog mit Darktable abgleichen." : "Keine Tags im Katalog."}
          </li>
        )}
      </ul>
    </div>
  );
}
