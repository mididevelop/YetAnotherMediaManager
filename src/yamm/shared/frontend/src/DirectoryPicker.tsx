import { type MouseEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { mediaApi } from "./api";
import type { DirEntry } from "./types";

interface Props {
  /** Currently selected folder (absolute path) or `null`. */
  selected: string | null;
  onSelect: (path: string) => void;
  title?: string;
  /** Change it to load the tree again (e.g. after folders were moved). */
  reloadKey?: number;
  /**
   * Catalog images directly in each folder (absolute path → count): such folders are
   * marked as imported, their ancestors as holding imported folders.
   */
  catalog?: ReadonlyMap<string, number>;
  /** Folders hidden (with everything below) unless "Ausgeblendete" is switched on. */
  hidden?: readonly string[];
  /** Hide or show a folder again (button on hover); absent: the list is not changed here. */
  onHide?: (path: string, hide: boolean) => void;
  /** Right click on a folder (Shift+right click keeps the browser's menu); absent: the browser's menu. */
  onContextMenu?: (path: string, event: MouseEvent) => void;
}

/** Whether `path` is `folder` or lies below it (whole path components). */
function within(path: string, folder: string): boolean {
  return path === folder || path.startsWith(`${folder}/`);
}

/** The entry of `hidden` that hides `path` (the folder itself or an ancestor), if any. */
export function hiddenBy(path: string, hidden: readonly string[] | undefined): string | null {
  return hidden?.find((folder) => within(path, folder)) ?? null;
}

/** Ancestors of `path` below `root`, including both, e.g. /r, /r/a, /r/a/b. */
function ancestorChain(root: string, path: string): string[] {
  if (path !== root && !path.startsWith(`${root}/`)) return [];
  const chain = [root];
  for (const part of path.slice(root.length).split("/").filter(Boolean)) {
    chain.push(`${chain[chain.length - 1]}/${part}`);
  }
  return chain;
}

function shortRoot(path: string): string {
  const parts = path.split("/").filter(Boolean);
  return parts.length > 2 ? `…/${parts.slice(-2).join("/")}` : path;
}

/** Lazy-loading folder tree over the configured media roots (`/api/dirs`). */
/** Every proper ancestor of the folders in `paths`. */
function ancestorsOf(paths: Iterable<string>): Set<string> {
  const found = new Set<string>();
  for (const path of paths) {
    for (let i = path.lastIndexOf("/"); i > 0; i = path.lastIndexOf("/", i - 1)) {
      const parent = path.slice(0, i);
      if (found.has(parent)) break;
      found.add(parent);
    }
  }
  return found;
}

/** Badge of a folder: its image count, coloured by how many of them are in the catalog. */
function CountBadge({ images, inCatalog }: { images: number; inCatalog: number }) {
  if (inCatalog === 0) {
    return images > 0 ? (
      <span className="ml-auto shrink-0 rounded bg-neutral-800 px-1.5 font-mono text-xs text-neutral-400">{images}</span>
    ) : null;
  }
  const complete = inCatalog >= images;
  return (
    <span
      className={`ml-auto shrink-0 rounded px-1.5 font-mono text-xs ${
        complete ? "bg-emerald-900/60 text-emerald-300" : "bg-amber-900/50 text-amber-300"
      }`}
      title={complete ? `Im Katalog (${inCatalog} Bilder)` : `${inCatalog} von ${images} Bildern im Katalog`}
    >
      {complete ? images || inCatalog : `${inCatalog}/${images}`}
    </span>
  );
}

export function DirectoryPicker({
  selected,
  onSelect,
  title = "Ordner",
  reloadKey = 0,
  catalog,
  hidden,
  onHide,
  onContextMenu,
}: Props) {
  const [roots, setRoots] = useState<DirEntry[] | null>(null);
  const [children, setChildren] = useState<Record<string, DirEntry[]>>({});
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [showHidden, setShowHidden] = useState(false);
  // Read the selection through a ref so `reload` stays stable and selecting a folder
  // never collapses the tree; reload re-opens the path to the current selection.
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const holding = useMemo(() => ancestorsOf(catalog?.keys() ?? []), [catalog]);

  const loadChildren = useCallback(async (path: string) => {
    setLoading((s) => new Set(s).add(path));
    try {
      const entries = await mediaApi.dirs(path);
      setChildren((c) => ({ ...c, [path]: entries }));
      return entries;
    } catch (e) {
      setError((e as Error).message);
      return [];
    } finally {
      setLoading((s) => {
        const next = new Set(s);
        next.delete(path);
        return next;
      });
    }
  }, []);

  const reload = useCallback(async () => {
    setError(null);
    setChildren({});
    setExpanded(new Set());
    try {
      const rootEntries = await mediaApi.roots();
      setRoots(rootEntries);
      // Re-open the tree down to the selected folder.
      const target = selectedRef.current;
      const root = target && rootEntries.find((r) => ancestorChain(r.path, target).length);
      if (root && target) {
        const chain = ancestorChain(root.path, target).slice(0, -1);
        for (const path of chain) await loadChildren(path);
        setExpanded(new Set(chain));
      }
    } catch (e) {
      setError((e as Error).message);
    }
  }, [loadChildren]);

  useEffect(() => {
    void reload();
  }, [reload, reloadKey]);

  async function toggle(entry: DirEntry) {
    const open = expanded.has(entry.path);
    setExpanded((s) => {
      const next = new Set(s);
      if (open) next.delete(entry.path);
      else next.add(entry.path);
      return next;
    });
    if (!open && !children[entry.path]) await loadChildren(entry.path);
  }

  /**
   * Hidden folders are left out unless switched on; the way to the selected folder stays
   * (dimmed) so it can be found.
   */
  function visible(entries: DirEntry[]): DirEntry[] {
    if (showHidden || !hidden?.length) return entries;
    return entries.filter((e) => !hiddenBy(e.path, hidden) || (selected !== null && within(selected, e.path)));
  }

  function renderNode(entry: DirEntry, depth: number, isRoot = false) {
    const open = expanded.has(entry.path);
    const active = entry.path === selected;
    const kids = children[entry.path];
    const inCatalog = catalog?.get(entry.path) ?? 0;
    const dimmed = hiddenBy(entry.path, hidden) !== null;
    const exact = hidden?.includes(entry.path) ?? false;
    return (
      <li key={entry.path}>
        <div
          className={`group flex items-center gap-1 rounded-md pr-2 text-sm ${
            active ? "bg-sky-600/30 text-white" : "text-neutral-300 hover:bg-neutral-800"
          } ${dimmed ? "opacity-50" : ""}`}
          style={{ paddingLeft: `${depth * 14 + 4}px` }}
          onContextMenu={
            onContextMenu
              ? (e) => {
                  if (e.shiftKey) return;
                  e.preventDefault();
                  onContextMenu(entry.path, e);
                }
              : undefined
          }
        >
          <button
            type="button"
            onClick={() => void toggle(entry)}
            disabled={!entry.has_children}
            className="flex size-6 shrink-0 items-center justify-center text-neutral-500 hover:text-neutral-200 disabled:invisible"
            aria-label={open ? "Zuklappen" : "Aufklappen"}
            aria-expanded={open}
          >
            <span className={`inline-block transition-transform ${open ? "rotate-90" : ""}`}>▸</span>
          </button>
          <button
            type="button"
            onClick={() => onSelect(entry.path)}
            onDoubleClick={() => entry.has_children && void toggle(entry)}
            className="flex min-w-0 flex-1 items-center gap-2 py-1 text-left"
            title={entry.path}
          >
            <span className={`truncate ${isRoot ? "font-medium" : ""}`}>
              {isRoot ? shortRoot(entry.name) : entry.name}
            </span>
            {inCatalog === 0 && holding.has(entry.path) && (
              <span
                className="size-1.5 shrink-0 rounded-full bg-emerald-500/70"
                title="Enthält Ordner im Katalog"
                aria-label="enthält Ordner im Katalog"
              />
            )}
            <CountBadge images={entry.image_count} inCatalog={inCatalog} />
          </button>
          {onHide && (exact || !dimmed) && (
            <button
              type="button"
              onClick={() => onHide(entry.path, !exact)}
              className={`shrink-0 rounded px-1 text-xs text-neutral-500 hover:bg-neutral-700 hover:text-neutral-100 focus:visible ${
                exact ? "" : "invisible group-hover:visible"
              }`}
              title={exact ? "In diesem Katalog wieder einblenden" : "In diesem Katalog ausblenden"}
              aria-label={exact ? `${entry.name} einblenden` : `${entry.name} ausblenden`}
            >
              {exact ? "👁" : "⊘"}
            </button>
          )}
        </div>
        {open && (
          <ul>
            {loading.has(entry.path) && !kids && (
              <li className="py-1 text-xs text-neutral-500" style={{ paddingLeft: `${depth * 14 + 34}px` }}>
                lädt …
              </li>
            )}
            {kids && visible(kids).map((child) => renderNode(child, depth + 1))}
          </ul>
        )}
      </li>
    );
  }

  return (
    <nav className="flex min-h-0 flex-1 flex-col" aria-label={title}>
      <header className="flex items-center justify-between gap-1 border-b border-neutral-800 px-3 py-3">
        <h2 className="text-xs font-semibold tracking-wider text-neutral-400 uppercase">{title}</h2>
        {hidden && hidden.length > 0 && (
          <button
            type="button"
            onClick={() => setShowHidden((s) => !s)}
            aria-pressed={showHidden}
            className={`ml-auto rounded px-2 py-0.5 text-xs hover:bg-neutral-800 hover:text-neutral-100 ${
              showHidden ? "text-sky-300" : "text-neutral-400"
            }`}
            title={showHidden ? "Ausgeblendete Ordner wieder verbergen" : "Ausgeblendete Ordner anzeigen (abgeschwächt)"}
          >
            {showHidden ? "👁" : "⊘"} Ausgeblendete ({hidden.length})
          </button>
        )}
        <button
          type="button"
          onClick={() => void reload()}
          className="rounded px-2 py-0.5 text-xs text-neutral-400 hover:bg-neutral-800 hover:text-neutral-100"
          title="Ordnerliste neu laden"
        >
          ⟳ Neu laden
        </button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        {error && <p className="mb-2 rounded bg-red-950/60 p-2 text-xs text-red-200">{error}</p>}
        {roots === null && !error && <p className="p-2 text-sm text-neutral-500">lädt …</p>}
        {roots?.length === 0 && (
          <p className="p-2 text-sm text-neutral-500">
            Keine Ordner freigegeben. Trage in <code>config/yamm.json</code> (oder <code>yamm.conf</code>) unter{" "}
            <code>Media</code> einen <code>Root</code> ein.
          </p>
        )}
        <ul>{roots && visible(roots).map((root) => renderNode(root, 0, true))}</ul>
      </div>
      {selected && (
        <footer className="border-t border-neutral-800 px-3 py-2">
          <p className="truncate font-mono text-xs text-neutral-500" title={selected}>
            {selected}
          </p>
        </footer>
      )}
    </nav>
  );
}
