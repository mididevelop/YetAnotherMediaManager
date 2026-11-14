import { useMemo, useState } from "react";
import type { CatalogFolder, DuplicateScope, Filters, Tag } from "../types";
import { FoldHeading, useFolded } from "./Fold";
import { TagMatch } from "./TagMatch";

interface Props {
  folders: CatalogFolder[];
  tags: Tag[];
  scope: DuplicateScope;
  onChange: (scope: DuplicateScope) => void;
}

const shortFolder = (path: string) => {
  const parts = path.split("/").filter(Boolean);
  return parts.length > 3 ? `…/${parts.slice(-3).join("/")}` : path;
};

/**
 * Folders and tags of the duplicate scan (the filter bar sets the rest). Several folders
 * can be ticked: their images are compared with each other; a click on a name chooses
 * only that folder. Both sections fold away like in the catalog sidebar.
 */
export function DuplicateSidebar({ folders, tags, scope, onChange }: Props) {
  const filters = scope.filters;
  const patch = (change: Partial<Filters>) => onChange({ ...scope, filters: { ...filters, ...change } });
  const [query, setQuery] = useState("");
  const needle = query.trim().toLocaleLowerCase("de");
  const visibleTags = useMemo(
    () => tags.filter((t) => !needle || t.path.toLocaleLowerCase("de").includes(needle)),
    [tags, needle],
  );
  const total = folders.reduce((n, f) => n + f.images, 0);
  const [folderQuery, setFolderQuery] = useState("");
  const folderNeedle = folderQuery.trim().toLocaleLowerCase("de");
  const chosen = new Set(scope.folders);
  // chosen folders stay visible while searching
  const visibleFolders = folders.filter(
    (f) => !folderNeedle || chosen.has(f.folder) || f.folder.toLocaleLowerCase("de").includes(folderNeedle),
  );
  const chosenImages = folders.filter((f) => chosen.has(f.folder)).reduce((n, f) => n + f.images, 0);
  const [foldersFolded, toggleFolders] = useFolded("duplicateFolders");
  const [tagsFolded, toggleTags] = useFolded("duplicateTags");
  // a folded section gives its room to the other one
  const folderListSize = tagsFolded ? "min-h-0 flex-1" : "max-h-[40%] min-h-16";
  const chosenHint = (text: string) => (
    <span className="ml-1 font-normal tracking-normal normal-case text-sky-300">· {text}</span>
  );

  function setFolders(next: string[]) {
    onChange({ ...scope, folders: next });
  }

  function toggleFolder(folder: string) {
    setFolders(chosen.has(folder) ? scope.folders.filter((f) => f !== folder) : [...scope.folders, folder]);
  }

  function toggleTag(path: string) {
    const next = filters.tags.includes(path) ? filters.tags.filter((t) => t !== path) : [...filters.tags, path];
    patch({ tags: next, untagged: false });
  }

  const folderRow = (folder: string, count: number) => {
    const on = chosen.has(folder);
    return (
      <li key={folder} className={`flex items-center gap-2 rounded-md px-2 ${on ? "bg-sky-600/30" : "hover:bg-neutral-800"}`}>
        <input
          type="checkbox"
          checked={on}
          onChange={() => toggleFolder(folder)}
          aria-label={`${folder} mitvergleichen`}
          className="size-3.5 shrink-0 accent-sky-500"
        />
        <button
          type="button"
          onClick={() => setFolders([folder])}
          title={`${folder}\nKlick: nur diesen Ordner · Kästchen: weiteren Ordner dazunehmen`}
          className={`flex min-w-0 flex-1 items-center gap-2 py-1 text-left text-sm ${on ? "text-white" : "text-neutral-300"}`}
        >
          <span className="truncate">{shortFolder(folder)}</span>
          <span className="ml-auto shrink-0 font-mono text-xs text-neutral-500">{count}</span>
        </button>
      </li>
    );
  };

  return (
    <nav className="flex min-h-0 flex-1 flex-col" aria-label="Scan-Auswahl">
      <div className="flex items-center gap-2 px-3 pt-3 pb-1">
        <FoldHeading folded={foldersFolded} onToggle={toggleFolders}>
          Ordner
          {foldersFolded && scope.folders.length === 1 && chosenHint(shortFolder(scope.folders[0]))}
        </FoldHeading>
        {scope.folders.length > 1 && (
          <span className="text-xs text-sky-300" title={`${chosenImages} Bilder in den gewählten Ordnern`}>
            {scope.folders.length} gewählt
          </span>
        )}
        <label className="ml-auto flex items-center gap-1.5 text-xs text-neutral-400">
          <input
            type="checkbox"
            checked={scope.recursive}
            onChange={(e) => onChange({ ...scope, recursive: e.target.checked })}
            className="size-3.5 accent-sky-500"
          />
          Unterordner
        </label>
      </div>
      {!foldersFolded && folders.length > 8 && (
        <div className="px-3 pb-1">
          <input
            value={folderQuery}
            onChange={(e) => setFolderQuery(e.target.value)}
            placeholder="Ordner filtern …"
            aria-label="Ordner filtern"
            className="w-full rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-sm outline-none focus:border-sky-500"
          />
        </div>
      )}
      <ul className={`${folderListSize} overflow-y-auto px-2`} aria-label="Ordner des Scans" hidden={foldersFolded}>
        <li>
          <button
            type="button"
            onClick={() => setFolders([])}
            aria-pressed={scope.folders.length === 0}
            className={`flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-sm ${scope.folders.length === 0 ? "bg-sky-600/30 text-white" : "text-neutral-300 hover:bg-neutral-800"}`}
          >
            <span className="truncate">Alle Ordner</span>
            <span className="ml-auto shrink-0 font-mono text-xs text-neutral-500">{total}</span>
          </button>
        </li>
        {visibleFolders.map((f) => folderRow(f.folder, f.images))}
      </ul>

      <div className="flex items-center gap-2 border-t border-neutral-800 px-3 pt-3 pb-1">
        <FoldHeading folded={tagsFolded} onToggle={toggleTags}>
          Tags
          {tagsFolded && filters.tags.length > 0 && chosenHint(`${filters.tags.length} gewählt`)}
        </FoldHeading>
        {!tagsFolded && <TagMatch filters={filters} onChange={patch} />}
      </div>
      <div className="px-3 pb-2" hidden={tagsFolded}>
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Tags filtern …"
          className="w-full rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-sm outline-none focus:border-sky-500"
        />
      </div>
      <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-2" hidden={tagsFolded}>
        {visibleTags.map((tag) => (
          <li key={tag.path}>
            <label
              className="flex cursor-pointer items-center gap-2 rounded-md py-1 pr-2 text-sm text-neutral-300 hover:bg-neutral-800"
              style={{ paddingLeft: `${(needle ? 0 : tag.depth) * 14 + 8}px` }}
              title={tag.path}
            >
              <input
                type="checkbox"
                checked={filters.tags.includes(tag.path)}
                onChange={() => toggleTag(tag.path)}
                className="size-3.5 accent-sky-500"
              />
              <span className={`truncate ${tag.total === 0 ? "text-neutral-500" : ""}`}>
                {needle ? tag.path.replaceAll("|", " › ") : tag.name}
              </span>
              <span className="ml-auto font-mono text-xs text-neutral-500">{tag.total}</span>
            </label>
          </li>
        ))}
        {tags.length === 0 && <li className="p-2 text-sm text-neutral-500">Keine Tags im Katalog.</li>}
      </ul>
    </nav>
  );
}
