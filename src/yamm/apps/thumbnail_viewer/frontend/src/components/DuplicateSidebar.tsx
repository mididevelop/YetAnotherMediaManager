import { useState } from "react";
import type { CatalogFolder, DuplicateScope, Filters, Tag } from "../types";
import { FoldHeading, useFolded } from "./Fold";
import { FolderTree } from "./FolderTree";
import { TagMatch } from "./TagMatch";
import { TagTree } from "./TagTree";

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
 * Folders and tags of the duplicate scan (the filter bar sets the rest). The folders are the
 * catalog's folder tree; several can be ticked: their images are compared with each other;
 * a click on a name chooses only that folder. Searching lists the matching folders flat.
 * The tags are the catalog's tag tree (only for choosing). Both sections fold away like in
 * the catalog sidebar.
 */
export function DuplicateSidebar({ folders, tags, scope, onChange }: Props) {
  const filters = scope.filters;
  const patch = (change: Partial<Filters>) => onChange({ ...scope, filters: { ...filters, ...change } });
  const [folderQuery, setFolderQuery] = useState("");
  const folderNeedle = folderQuery.trim().toLocaleLowerCase("de");
  const chosen = new Set(scope.folders);
  // chosen folders stay visible while searching
  const foundFolders = folders.filter(
    (f) => chosen.has(f.folder) || f.folder.toLocaleLowerCase("de").includes(folderNeedle),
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
    patch({ tags: next, excludeTags: filters.excludeTags.filter((t) => t !== path), untagged: false });
  }

  function toggleExcluded(path: string) {
    const left = filters.excludeTags;
    const next = left.includes(path) ? left.filter((t) => t !== path) : [...left, path];
    patch({ excludeTags: next, tags: filters.tags.filter((t) => t !== path), untagged: false });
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
      {folderNeedle ? (
        <ul className={`${folderListSize} overflow-y-auto px-2`} aria-label="Ordner des Scans" hidden={foldersFolded}>
          {foundFolders.map((f) => folderRow(f.folder, f.images))}
          {foundFolders.length === 0 && <li className="p-2 text-sm text-neutral-500">Kein Ordner passt.</li>}
        </ul>
      ) : (
        <FolderTree
          folders={folders}
          selected={null}
          onSelect={(folder) => setFolders(folder ? [folder] : [])}
          choice={{ chosen: scope.folders, onToggle: toggleFolder, recursive: scope.recursive }}
          label="Ordner des Scans"
          hidden={foldersFolded}
          className={`${folderListSize} overflow-y-auto px-2`}
        />
      )}

      <div className="flex items-center gap-2 border-t border-neutral-800 px-3 pt-3 pb-1">
        <FoldHeading folded={tagsFolded} onToggle={toggleTags}>
          Tags
          {tagsFolded && filters.tags.length > 0 && chosenHint(`${filters.tags.length} gewählt`)}
          {tagsFolded && filters.excludeTags.length > 0 && chosenHint(`${filters.excludeTags.length} ausgeschlossen`)}
        </FoldHeading>
        {!tagsFolded && <TagMatch filters={filters} onChange={patch} />}
      </div>
      {tagsFolded ? (
        <div className="flex-1" />
      ) : (
        <TagTree
          tags={tags}
          selected={filters.tags}
          onToggle={toggleTag}
          excluded={filters.excludeTags}
          onExclude={toggleExcluded}
        />
      )}
    </nav>
  );
}
