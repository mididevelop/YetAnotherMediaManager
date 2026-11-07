import { useEffect, useMemo, useState } from "react";
import { ancestorPaths, buildFolderTree, type FolderNode } from "../folderTree";
import { loadValue, save } from "../storage";
import type { CatalogFolder } from "../types";

interface Props {
  folders: CatalogFolder[];
  /** the folder the catalog is filtered by */
  selected: string | null;
  onSelect: (folder: string | null) => void;
}

const OPEN_KEY = "yamm.thumbnails.openFolders";

/**
 * The catalog's folders like the Explorer's navigation pane: the parent folders first;
 * a click opens a folder (its sub-folders appear below) and shows the images that lie
 * directly in it. A folder with images only in its sub-folders just opens.
 */
export function FolderTree({ folders, selected, onSelect }: Props) {
  const tree = useMemo(() => buildFolderTree(folders), [folders]);
  const [open, setOpen] = useState<Set<string>>(() => new Set(loadValue<string[]>(OPEN_KEY, [])));
  const all = folders.reduce((sum, f) => sum + f.images, 0);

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

  // the selected folder (e.g. from a saved filter) is shown: its parents open
  useEffect(() => {
    const parents = ancestorPaths(tree, selected).filter((p) => !open.has(p));
    if (parents.length > 0) update(new Set([...open, ...parents]));
    // biome-ignore lint/correctness/useExhaustiveDependencies: only a new selection or tree opens parents
  }, [tree, selected]);

  function row(node: FolderNode, depth: number) {
    const expandable = node.children.length > 0;
    const isOpen = open.has(node.path);
    const active = selected === node.path;
    return (
      <li key={node.path}>
        <div
          className={`flex items-center rounded-md ${active ? "bg-sky-600/25 text-white" : "text-neutral-300 hover:bg-neutral-800"}`}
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
          <button
            type="button"
            onClick={() => {
              if (expandable) toggle(node.path, node.images > 0 ? true : undefined);
              if (node.images > 0) onSelect(node.path);
            }}
            title={node.path}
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
        {expandable && isOpen && <ul>{node.children.map((child) => row(child, depth + 1))}</ul>}
      </li>
    );
  }

  return (
    <ul className="text-sm">
      <li>
        <button
          type="button"
          onClick={() => onSelect(null)}
          className={`flex w-full items-center gap-2 rounded-md px-2 py-1 text-left ${selected === null ? "bg-sky-600/25 text-white" : "text-neutral-300 hover:bg-neutral-800"}`}
        >
          <span className="truncate">Alle Ordner</span>
          <span className="ml-auto font-mono text-xs text-neutral-500">{all}</span>
        </button>
      </li>
      {tree.map((node) => row(node, 0))}
    </ul>
  );
}
