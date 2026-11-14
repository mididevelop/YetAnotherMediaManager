import { useEffect, useMemo, useState } from "react";
import { ancestorPaths, buildFolderTree, type FolderNode } from "../folderTree";
import { loadValue, save } from "../storage";
import type { CatalogFolder } from "../types";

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
}

const OPEN_KEY = "yamm.thumbnails.openFolders";

/**
 * The catalog's folders like the Explorer's navigation pane: the parent folders first;
 * a click opens a folder (its sub-folders appear below) and shows the images that lie
 * directly in it. A folder with images only in its sub-folders just opens.
 *
 * With `choice` every folder gets a box to add it to the chosen ones; a click on a name
 * still chooses only that folder.
 */
export function FolderTree({ folders, selected, onSelect, choice, label, hidden, className = "" }: Props) {
  const tree = useMemo(() => buildFolderTree(folders), [folders]);
  const [open, setOpen] = useState<Set<string>>(() => new Set(loadValue<string[]>(OPEN_KEY, [])));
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

  // the chosen folders (e.g. from a saved filter) are shown: their parents open
  useEffect(() => {
    const parents = [...chosen].flatMap((path) => ancestorPaths(tree, path)).filter((p) => !open.has(p));
    if (parents.length > 0) update(new Set([...open, ...parents]));
    // biome-ignore lint/correctness/useExhaustiveDependencies: only a new choice or tree opens parents
  }, [tree, chosen]);

  function row(node: FolderNode, depth: number) {
    const expandable = node.children.length > 0;
    const isOpen = open.has(node.path);
    const active = chosen.has(node.path);
    const selectable = node.images > 0 || (choice?.recursive ?? false);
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
        {expandable && isOpen && <ul>{node.children.map((child) => row(child, depth + 1))}</ul>}
      </li>
    );
  }

  return (
    <ul className={`text-sm ${className}`} aria-label={label} hidden={hidden}>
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
      {tree.map((node) => row(node, 0))}
    </ul>
  );
}
