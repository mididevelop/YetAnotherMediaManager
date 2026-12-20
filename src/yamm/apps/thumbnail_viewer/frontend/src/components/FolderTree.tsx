import { type MouseEvent, useEffect, useMemo, useRef, useState } from "react";
import { ancestorPaths, buildFolderTree, type FolderNode } from "../folderTree";
import { loadValue, save } from "../storage";
import { cachedGroups, GROUP_FROM, groupEntries, groupId, groupOf, type TreeGroup as Group } from "../treeGroups";
import type { CatalogFolder } from "../types";
import { TreeGroup } from "./TreeGroup";

/** Several folders at once (duplicate scan): a box per folder adds it to the choice. */
export interface FolderChoice {
  chosen: string[];
  onToggle: (folder: string) => void;
  /** folders count with their sub-folders: one without images of its own can be chosen */
  recursive: boolean;
}

interface Props {
  folders: CatalogFolder[];
  /** the folder the catalog is filtered by (ignored with `choice`) */
  selected: string | null;
  /** a click on a name: only this folder (`null`: all folders) */
  onSelect: (folder: string | null) => void;
  choice?: FolderChoice;
  /** accessible name of the list */
  label?: string;
  hidden?: boolean;
  className?: string;
  /** a quick filter above the tree (like the tags'): finds folders by name */
  filterable?: boolean;
  /** a folder to show (e.g. of the artist opened): opened with its parents, scrolled to, marked */
  reveal?: string | null;
  /** right click on a folder (its menu) */
  onContextMenu?: (path: string, event: MouseEvent) => void;
}

const OPEN_KEY = "yamm.thumbnails.openFolders";

const lower = (text: string) => text.toLocaleLowerCase("de");

const labelOf = (node: FolderNode) => node.label;

/** Whether `path` is `node` or lies below it. */
const holds = (node: FolderNode, path: string) => node.path === path || path.startsWith(`${node.path}/`);

/** Whether `node` or one below it matches `needle` (a match shows its sub-folders too). */
function hasMatch(node: FolderNode, needle: string): boolean {
  return lower(node.label).includes(needle) || node.children.some((child) => hasMatch(child, needle));
}

/**
 * The catalog's folders like the Explorer's navigation pane: the parent folders first;
 * a click opens a folder (its sub-folders appear below) and shows the images that lie
 * directly in it. A folder with images only in its sub-folders just opens.
 *
 * With `choice` every folder gets a box to add it to the chosen ones; a click on a name
 * still chooses only that folder.
 *
 * With `filterable` a quick filter shows only the folders whose name contains the text,
 * with their parents (opened) and sub-folders.
 *
 * A level with many sub-folders shows letter groups instead (spec: baum-gruppen); their
 * open state is kept with the open folders (`<level>#<group>`).
 */
export function FolderTree({
  folders,
  selected,
  onSelect,
  choice,
  label,
  hidden,
  className = "",
  filterable,
  reveal = null,
  onContextMenu,
}: Props) {
  const tree = useMemo(() => buildFolderTree(folders), [folders]);
  const groupCache = useMemo(() => new WeakMap<readonly FolderNode[], Group<FolderNode>[] | null>(), [tree]);
  const [open, setOpen] = useState<Set<string>>(() => new Set(loadValue<string[]>(OPEN_KEY, [])));
  const [query, setQuery] = useState("");
  const needle = lower(query.trim());
  const all = folders.reduce((sum, f) => sum + f.images, 0);
  const picked = choice?.chosen;
  const chosen = useMemo(() => new Set(picked ?? (selected ? [selected] : [])), [picked, selected]);

  function update(next: Set<string>) {
    setOpen(next);
    save(OPEN_KEY, [...next]);
  }

  function toggle(path: string, to?: boolean) {
    const next = new Set(open);
    if (to ?? !next.has(path)) next.add(path);
    else next.delete(path);
    update(next);
  }

  /** The groups to open so that `path` shows: one per grouped level on the way down. */
  function groupsTo(path: string): string[] {
    const found: string[] = [];
    let nodes = tree;
    let level = "";
    for (;;) {
      const node = nodes.find((n) => holds(n, path));
      if (!node) return found;
      const groups = cachedGroups(groupCache, nodes, labelOf);
      const group = groups && groupOf(groups, (n) => n === node);
      if (group) found.push(groupId(level, group.key));
      if (node.path === path) return found;
      nodes = node.children;
      level = node.path;
    }
  }

  // the chosen folders (e.g. from a saved filter) are shown: their parents and groups open
  useEffect(() => {
    const parents = [...chosen]
      .flatMap((path) => [...ancestorPaths(tree, path), ...groupsTo(path)])
      .filter((p) => !open.has(p));
    if (parents.length > 0) update(new Set([...open, ...parents]));
    // biome-ignore lint/correctness/useExhaustiveDependencies: only a new choice or tree opens parents
  }, [tree, chosen]);

  // the folder to show opens with its parents and groups (and itself) and is scrolled to once
  const scrolledTo = useRef<string | null>(null);
  useEffect(() => {
    scrolledTo.current = null;
    if (!reveal) return;
    const wanted = [...ancestorPaths(tree, reveal), ...groupsTo(reveal), reveal].filter((p) => !open.has(p));
    if (wanted.length > 0) update(new Set([...open, ...wanted]));
    // biome-ignore lint/correctness/useExhaustiveDependencies: only a new folder or tree opens it
  }, [tree, reveal]);
  useEffect(() => {
    if (!reveal || scrolledTo.current === reveal) return;
    const row = document.querySelector(`[data-folder="${CSS.escape(reveal)}"]`);
    if (!row) return;
    scrolledTo.current = reveal;
    row.scrollIntoView({ block: "center" });
  });

  /** `shown`: a parent matched the filter, so the whole branch is shown */
  function row(node: FolderNode, depth: number, shown = false) {
    const matched = shown || !needle || lower(node.label).includes(needle);
    if (!matched && !hasMatch(node, needle)) return null;
    const expandable = node.children.length > 0;
    // filtering opens the parents of the matches (a match itself keeps its state)
    const isOpen = needle && !matched ? true : open.has(node.path);
    const active = chosen.has(node.path);
    const shownFor = node.path === reveal;
    const selectable = node.images > 0 || (choice?.recursive ?? false);
    return (
      <li key={node.path}>
        <div
          data-folder={node.path}
          onContextMenu={
            onContextMenu &&
            ((event) => {
              if (event.shiftKey) return;
              event.preventDefault();
              onContextMenu(node.path, event);
            })
          }
          className={`flex items-center rounded-md ${active ? "bg-sky-600/25 text-white" : "text-neutral-300 hover:bg-neutral-800"} ${
            shownFor ? "ring-1 ring-violet-500/80" : ""
          }`}
          style={{ paddingLeft: depth * 12 }}
        >
          <button
            type="button"
            onClick={() => toggle(node.path)}
            disabled={!expandable}
            aria-label={isOpen ? `${node.label} zuklappen` : `${node.label} aufklappen`}
            aria-expanded={expandable ? isOpen : undefined}
            className="w-5 shrink-0 py-1 text-center text-xs text-neutral-500 enabled:hover:text-neutral-200"
          >
            {expandable ? (isOpen ? "▾" : "▸") : ""}
          </button>
          {choice && (
            <input
              type="checkbox"
              checked={active}
              disabled={!selectable}
              onChange={() => choice.onToggle(node.path)}
              aria-label={`${node.path} mitvergleichen`}
              title={selectable ? "weiteren Ordner dazunehmen" : "keine eigenen Bilder (Unterordner einschließen)"}
              className="mr-1.5 size-3.5 shrink-0 accent-sky-500 disabled:opacity-30"
            />
          )}
          <button
            type="button"
            onClick={() => {
              if (expandable) toggle(node.path, selectable ? true : undefined);
              if (selectable) onSelect(node.path);
            }}
            title={choice ? `${node.path}\nKlick: nur diesen Ordner · Kästchen: weiteren Ordner dazunehmen` : node.path}
            className="flex min-w-0 flex-1 items-center gap-2 py-1 pr-2 text-left"
          >
            <span className="truncate">{node.label}</span>
            <span
              className="ml-auto font-mono text-xs text-neutral-500"
              title={node.images === node.total ? undefined : `${node.images} direkt, ${node.total} mit Unterordnern`}
            >
              {node.total}
            </span>
          </button>
        </div>
        {expandable && isOpen && <ul>{level(node.children, depth + 1, node.path, node.label, matched && needle !== "")}</ul>}
      </li>
    );
  }

  /**
   * The rows of one level: flat, or in letter groups when it is long. While filtering the
   * matches stand flat, unless there are still many of them; then all groups are open.
   */
  function level(nodes: FolderNode[], depth: number, path: string, name: string, shown = false) {
    const filtering = needle !== "";
    const hits = filtering && !shown ? nodes.filter((n) => hasMatch(n, needle)) : nodes;
    const groups = !filtering
      ? cachedGroups(groupCache, nodes, labelOf)
      : hits.length >= GROUP_FROM
        ? groupEntries(hits, labelOf)
        : null;
    if (!groups) return hits.map((node) => row(node, depth, shown));
    return groups.map((group) => {
      const id = groupId(path, group.key);
      return (
        <TreeGroup
          key={id}
          label={group.label}
          parent={name}
          count={group.entries.length}
          total={group.entries.reduce((sum, n) => sum + n.total, 0)}
          open={filtering || open.has(id)}
          onToggle={() => toggle(id)}
          indent={depth * 12}
          chosen={group.entries.filter((n) => [...chosen].some((c) => holds(n, c))).length}
        >
          {group.entries.map((node) => row(node, depth + 1, shown))}
        </TreeGroup>
      );
    });
  }

  const rows = level(tree, 0, "", "");
  const list = (
    <ul className={`text-sm ${filterable ? "" : className}`} aria-label={label} hidden={filterable ? undefined : hidden}>
      <li>
        <button
          type="button"
          onClick={() => onSelect(null)}
          aria-pressed={choice ? chosen.size === 0 : undefined}
          className={`flex w-full items-center gap-2 rounded-md px-2 py-1 text-left ${chosen.size === 0 ? "bg-sky-600/25 text-white" : "text-neutral-300 hover:bg-neutral-800"}`}
        >
          <span className="truncate">Alle Ordner</span>
          <span className="ml-auto font-mono text-xs text-neutral-500">{all}</span>
        </button>
      </li>
      {rows}
      {needle && rows.length === 0 && (
        <li className="px-2 py-1 text-neutral-500">Kein Ordner passt zu „{query.trim()}“.</li>
      )}
    </ul>
  );
  if (!filterable) return list;
  return (
    <div className={className} hidden={hidden}>
      <input
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && setQuery("")}
        placeholder="Ordner filtern …"
        aria-label="Ordner filtern"
        className="mb-1 w-full rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-sm outline-none focus:border-sky-500"
      />
      {list}
    </div>
  );
}
