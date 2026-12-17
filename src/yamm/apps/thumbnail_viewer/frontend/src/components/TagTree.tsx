import { useContext, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { ActiveCatalog } from "../catalog";
import { loadValue, save } from "../storage";
import { cachedGroups, GROUP_FROM, groupEntries, groupId, groupOf, type TreeGroup as Group } from "../treeGroups";
import type { Tag } from "../types";
import { TreeGroup } from "./TreeGroup";

interface Props {
  tags: Tag[];
  selected: string[];
  onToggle: (path: string) => void;
  /** tags whose images are left out; with `onExclude` each row can exclude its tag (⊘) */
  excluded?: string[];
  onExclude?: (path: string) => void;
  /** without `onCreate`, `onRename` and `onDelete` the tree only chooses tags */
  onCreate?: (path: string) => Promise<boolean>;
  onRename?: (tag: Tag, name: string) => Promise<boolean>;
  onDelete?: (tag: Tag) => void;
  /** replace the synonyms of a tag */
  onSynonyms?: (tag: Tag, synonyms: string[]) => Promise<boolean>;
  /** merge a tag into the one with the path `into` */
  onMerge?: (tag: Tag, into: string) => Promise<boolean>;
}

/** What the inline input of a row edits. */
type EditMode = "rename" | "synonyms" | "merge";

const EDIT_LABEL: Record<EditMode, string> = {
  rename: "umbenennen",
  synonyms: "Synonyme (mit Komma getrennt)",
  merge: "zusammenführen in (Tag-Pfad)",
};

const lower = (text: string) => text.toLocaleLowerCase("de");

const nameOf = (tag: Tag) => tag.name;

/** Whether `path` is `tag` or lies below it. */
const holds = (tag: Tag, path: string) => tag.path === path || path.startsWith(`${tag.path}|`);

/** What the tree remembers per catalog: the closed tags and the open letter groups (by path). */
interface TreeState {
  closed: string[];
  groups: string[];
}

const EMPTY: TreeState = { closed: [], groups: [] };

/** Storage key of the tree's state in a catalog (tag paths mean something else in each). */
export const tagTreeKey = (database: string) => `yamm.thumbnails.tagTree.${database}`;

/**
 * Hierarchical tag list with checkboxes, hierarchical counts and a quick filter.
 * Every tag can be renamed, deleted, given synonyms (≈) and merged into another tag (⤵)
 * if the handlers are given; tags created in YAMM are marked (●). The quick filter finds
 * tags by their synonyms too. With `onExclude` a tag can be excluded instead (⊘, red).
 *
 * A tag with many sub-tags shows letter groups (spec: baum-gruppen). Which tags are closed
 * and which groups are open is remembered per catalog.
 */
export function TagTree({
  tags,
  selected,
  onToggle,
  excluded = [],
  onExclude,
  onCreate,
  onRename,
  onDelete,
  onSynonyms,
  onMerge,
}: Props) {
  const [query, setQuery] = useState("");
  const database = useContext(ActiveCatalog)?.database ?? null;
  const storageKey = database ? tagTreeKey(database) : null;
  const [state, setState] = useState<{ key: string | null; closed: Set<string>; groups: Set<string> }>(() =>
    restore(storageKey),
  );
  // another catalog (or the catalog only now known): its own state
  const current = state.key === storageKey ? state : restore(storageKey);
  if (current !== state) setState(current);
  const { closed, groups: openGroups } = current;
  const [creating, setCreating] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: number; mode: EditMode; value: string } | null>(null);

  async function submitCreate(event: FormEvent) {
    event.preventDefault();
    if (creating?.trim() && onCreate && (await onCreate(creating.trim()))) setCreating(null);
  }

  async function submitEdit(event: FormEvent, tag: Tag) {
    event.preventDefault();
    if (!editing) return;
    const value = editing.value.trim();
    let done = false;
    if (editing.mode === "synonyms") {
      const words = value
        .split(",")
        .map((w) => w.trim())
        .filter(Boolean);
      done = words.join(",") === tag.synonyms.join(",") || (!!onSynonyms && (await onSynonyms(tag, words)));
    } else if (!value) {
      return;
    } else if (editing.mode === "rename") {
      done = value === tag.name || (!!onRename && (await onRename(tag, value)));
    } else {
      done = !!onMerge && (await onMerge(tag, value));
    }
    if (done) setEditing(null);
  }

  const children = useMemo(() => {
    const map = new Map<number | null, Tag[]>();
    for (const tag of tags) map.set(tag.parent_id, [...(map.get(tag.parent_id) ?? []), tag]);
    return map;
  }, [tags]);

  const needle = lower(query.trim());
  const matches = (tag: Tag) =>
    !needle || lower(tag.path).includes(needle) || tag.synonyms.some((w) => lower(w).includes(needle));
  const visible = (tag: Tag): boolean =>
    matches(tag) || (children.get(tag.id) ?? []).some(visible);

  const groupCache = useMemo(() => new WeakMap<readonly Tag[], Group<Tag>[] | null>(), [children]);

  function store(nextClosed: Set<string>, nextGroups: Set<string>) {
    setState({ key: storageKey, closed: nextClosed, groups: nextGroups });
    if (storageKey) save(storageKey, { closed: [...nextClosed], groups: [...nextGroups] } satisfies TreeState);
  }

  const flip = (set: Set<string>, item: string, to = !set.has(item)) => {
    const next = new Set(set);
    if (to) next.add(item);
    else next.delete(item);
    return next;
  };

  const toggleCollapse = (path: string) => store(flip(closed, path), openGroups);
  const toggleGroup = (id: string) => store(closed, flip(openGroups, id));

  // a newly chosen or excluded tag is shown: its parents and groups open (once per choice)
  const marked = [...selected, ...excluded];
  const markedKey = `${storageKey}\n${tags.length > 0}\n${marked.join("\n")}`;
  const shownFor = useRef<string | null>(null);
  useEffect(() => {
    if (tags.length === 0 || shownFor.current === markedKey) return;
    shownFor.current = markedKey;
    const nextClosed = new Set(closed);
    const nextGroups = new Set(openGroups);
    for (const path of marked) {
      let parent: Tag | null = null;
      for (;;) {
        const kids: Tag[] = children.get(parent?.id ?? null) ?? [];
        const tag = kids.find((t) => holds(t, path));
        if (!tag) break;
        const groups = cachedGroups(groupCache, kids, nameOf);
        const group = groups && groupOf(groups, (t) => t === tag);
        if (group) nextGroups.add(groupId(parent?.path ?? "", group.key));
        if (tag.path === path) break;
        nextClosed.delete(tag.path);
        parent = tag;
      }
    }
    if (nextClosed.size !== closed.size || nextGroups.size !== openGroups.size) store(nextClosed, nextGroups);
    // biome-ignore lint/correctness/useExhaustiveDependencies: only a new choice opens groups
  }, [markedKey]);

  /**
   * The rows of one level: flat, or in letter groups when it is long. While filtering the
   * matches stand flat, unless there are still many of them; then all groups are open.
   */
  function level(kids: Tag[], parent: Tag | null, shift = 0) {
    const filtering = needle !== "";
    const hits = filtering ? kids.filter(visible) : kids;
    const groups = !filtering
      ? cachedGroups(groupCache, kids, nameOf)
      : hits.length >= GROUP_FROM
        ? groupEntries(hits, nameOf)
        : null;
    if (!groups) return hits.map((tag) => render(tag, shift));
    const depth = parent ? parent.depth + 1 : 0;
    return groups.map((group) => {
      const id = groupId(parent?.path ?? "", group.key);
      return (
        <TreeGroup
          key={id}
          label={group.label}
          parent={parent?.name ?? ""}
          count={group.entries.length}
          total={group.entries.reduce((sum, t) => sum + t.total, 0)}
          open={filtering || openGroups.has(id)}
          onToggle={() => toggleGroup(id)}
          indent={(depth + shift) * 14 + 4}
          chosen={group.entries.filter((t) => selected.some((p) => holds(t, p))).length}
          excluded={group.entries.filter((t) => excluded.some((p) => holds(t, p))).length}
        >
          {group.entries.map((tag) => render(tag, shift + 1))}
        </TreeGroup>
      );
    });
  }

  /** `shift`: levels the row is pushed in further (inside a group) */
  function render(tag: Tag, shift = 0) {
    if (!visible(tag)) return null;
    const kids = children.get(tag.id) ?? [];
    const open = needle !== "" || !closed.has(tag.path);
    const checked = selected.includes(tag.path);
    const left = excluded.includes(tag.path);
    const rowStyle = checked
      ? "bg-sky-600/25 text-white"
      : left
        ? "bg-red-900/30 text-red-200"
        : "text-neutral-300 hover:bg-neutral-800";
    return (
      <li key={tag.id}>
        <div
          className={`group/tag flex items-center gap-1 rounded-md pr-2 text-sm ${rowStyle}`}
          style={{ paddingLeft: `${(tag.depth + shift) * 14 + 4}px` }}
        >
          <button
            type="button"
            onClick={() => toggleCollapse(tag.path)}
            disabled={!kids.length}
            className="flex size-5 shrink-0 items-center justify-center text-neutral-500 hover:text-neutral-200 disabled:invisible"
            aria-label={open ? "Zuklappen" : "Aufklappen"}
          >
            <span className={`inline-block transition-transform ${open ? "rotate-90" : ""}`}>▸</span>
          </button>
          {editing?.id === tag.id ? (
            <form onSubmit={(e) => void submitEdit(e, tag)} className="flex min-w-0 flex-1 py-0.5">
              <input
                autoFocus
                value={editing.value}
                onChange={(e) => setEditing({ ...editing, value: e.target.value })}
                onKeyDown={(e) => e.key === "Escape" && setEditing(null)}
                onBlur={() => setEditing(null)}
                list={editing.mode === "merge" ? "tag-tree-merge-targets" : undefined}
                placeholder={editing.mode === "synonyms" ? "Veranda, terrace, patio" : undefined}
                className="min-w-0 flex-1 rounded border border-sky-500 bg-neutral-950 px-1.5 py-0.5 text-sm outline-none"
                aria-label={`${tag.path} ${EDIT_LABEL[editing.mode]}`}
                title={`${tag.path} ${EDIT_LABEL[editing.mode]} · Enter übernimmt, Esc bricht ab`}
              />
              {editing.mode === "merge" && (
                <datalist id="tag-tree-merge-targets">
                  {tags
                    .filter((t) => t.id !== tag.id && !t.path.startsWith(`${tag.path}|`))
                    .map((t) => (
                      <option key={t.id} value={t.path} />
                    ))}
                </datalist>
              )}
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
                <span className={`truncate ${tag.total === 0 ? "text-neutral-500" : ""} ${left ? "line-through" : ""}`}>
                  {tag.name}
                </span>
                {tag.synonyms.length > 0 && (
                  <span className="shrink-0 text-[10px] text-violet-300" title={`Synonyme: ${tag.synonyms.join(", ")}`}>
                    ≈
                  </span>
                )}
                {tag.user_created && (
                  <span className="shrink-0 text-[10px] text-emerald-400" title="in YAMM angelegt">
                    ●
                  </span>
                )}
              </label>
              {(onRename || onDelete || onSynonyms || onMerge) && (
                <span className="hidden shrink-0 gap-1 text-xs text-neutral-400 group-hover/tag:flex">
                  {onRename && (
                    <button
                      type="button"
                      onClick={() => setEditing({ id: tag.id, mode: "rename", value: tag.name })}
                      className="hover:text-white"
                      title="Umbenennen"
                    >
                      ✎
                    </button>
                  )}
                  {onSynonyms && (
                    <button
                      type="button"
                      onClick={() => setEditing({ id: tag.id, mode: "synonyms", value: tag.synonyms.join(", ") })}
                      className="hover:text-white"
                      title="Synonyme: andere Wörter für dasselbe (mit Komma getrennt)"
                    >
                      ≈
                    </button>
                  )}
                  {onMerge && (
                    <button
                      type="button"
                      onClick={() => setEditing({ id: tag.id, mode: "merge", value: "" })}
                      className="hover:text-white"
                      title="In einen anderen Tag zusammenführen (der Name wird dessen Synonym)"
                    >
                      ⤵
                    </button>
                  )}
                  {onDelete && (
                    <button type="button" onClick={() => onDelete(tag)} className="hover:text-red-400" title="Löschen">
                      🗑
                    </button>
                  )}
                </span>
              )}
              {onExclude && (
                <button
                  type="button"
                  onClick={() => onExclude(tag.path)}
                  className={`shrink-0 text-xs ${left ? "text-red-400 hover:text-red-200" : "hidden text-neutral-500 group-hover/tag:inline hover:text-red-400"}`}
                  aria-pressed={left}
                  aria-label={`${tag.path} ausschließen`}
                  title={left ? "Nicht mehr ausschließen" : "Bilder mit diesem Tag ausblenden"}
                >
                  ⊘
                </button>
              )}
              <span className="ml-1 shrink-0 font-mono text-xs text-neutral-500">{tag.total}</span>
            </>
          )}
        </div>
        {open && kids.length > 0 && <ul>{level(kids, tag, shift)}</ul>}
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
        {level(children.get(null) ?? [], null)}
        {tags.length === 0 && (
          <li className="p-2 text-sm text-neutral-500">
            {onCreate ? "Keine Tags – Katalog mit Darktable abgleichen." : "Keine Tags im Katalog."}
          </li>
        )}
      </ul>
    </div>
  );
}

function restore(key: string | null): { key: string | null; closed: Set<string>; groups: Set<string> } {
  const saved = key ? loadValue<TreeState>(key, EMPTY) : EMPTY;
  return { key, closed: new Set(saved.closed ?? []), groups: new Set(saved.groups ?? []) };
}
