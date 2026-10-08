import { useMemo, useState } from "react";
import type { CatalogFolder, DuplicateScope, Filters, Tag } from "../types";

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

const toggle = (active: boolean) =>
  `rounded-md border px-2 py-0.5 text-xs ${active ? "border-sky-500 bg-sky-600/30 text-white" : "border-neutral-700 text-neutral-400 hover:bg-neutral-800"}`;

/** Folder and tags of the duplicate scan's filter (the filter bar sets the rest). */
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

  function toggleTag(path: string) {
    const next = filters.tags.includes(path) ? filters.tags.filter((t) => t !== path) : [...filters.tags, path];
    patch({ tags: next });
  }

  const folderButton = (folder: string | null, label: string, count: number) => (
    <li key={folder ?? ""}>
      <button
        type="button"
        onClick={() => patch({ folder })}
        title={folder ?? "alle Ordner"}
        aria-pressed={filters.folder === folder}
        className={`flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-sm ${filters.folder === folder ? "bg-sky-600/30 text-white" : "text-neutral-300 hover:bg-neutral-800"}`}
      >
        <span className="truncate">{label}</span>
        <span className="ml-auto shrink-0 font-mono text-xs text-neutral-500">{count}</span>
      </button>
    </li>
  );

  return (
    <nav className="flex min-h-0 flex-1 flex-col" aria-label="Scan-Auswahl">
      <div className="flex items-center gap-2 px-3 pt-3 pb-1">
        <h2 className="text-xs font-semibold tracking-wider text-neutral-400 uppercase">Ordner</h2>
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
      <ul className="max-h-[40%] min-h-16 overflow-y-auto px-2">
        {folderButton(null, "Alle Ordner", total)}
        {folders.map((f) => folderButton(f.folder, shortFolder(f.folder), f.images))}
      </ul>

      <div className="flex items-center gap-2 border-t border-neutral-800 px-3 pt-3 pb-1">
        <h2 className="text-xs font-semibold tracking-wider text-neutral-400 uppercase">Tags</h2>
        <span className="ml-auto flex gap-1" role="group" aria-label="Tag-Verknüpfung">
          <button type="button" className={toggle(filters.match === "all")} onClick={() => patch({ match: "all" })}>
            UND
          </button>
          <button type="button" className={toggle(filters.match === "any")} onClick={() => patch({ match: "any" })}>
            ODER
          </button>
        </span>
      </div>
      <div className="px-3 pb-2">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Tags filtern …"
          className="w-full rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-sm outline-none focus:border-sky-500"
        />
      </div>
      <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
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
