import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { CatalogFolder, CatalogScope, CatalogTag } from "../types";

interface Props {
  scope: CatalogScope;
  onChange: (scope: CatalogScope) => void;
}

const shortFolder = (path: string) => {
  const parts = path.split("/").filter(Boolean);
  return parts.length > 3 ? `…/${parts.slice(-3).join("/")}` : path;
};

const toggle = (active: boolean) =>
  `rounded-md border px-2 py-0.5 text-xs ${active ? "border-sky-500 bg-sky-600/30 text-white" : "border-neutral-700 text-neutral-400 hover:bg-neutral-800"}`;

/** Darktable catalog as scan source: one folder (or all) and optional tags. */
export function CatalogPicker({ scope, onChange }: Props) {
  const [folders, setFolders] = useState<CatalogFolder[] | null>(null);
  const [tags, setTags] = useState<CatalogTag[]>([]);
  const [query, setQuery] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.catalogFolders(), api.catalogTags()])
      .then(([f, t]) => {
        setFolders(f);
        setTags(t);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  const needle = query.trim().toLocaleLowerCase("de");
  const visibleTags = useMemo(
    () => tags.filter((t) => !needle || t.path.toLocaleLowerCase("de").includes(needle)),
    [tags, needle],
  );
  const total = folders?.reduce((n, f) => n + f.images, 0) ?? 0;

  function toggleTag(path: string) {
    const next = scope.tags.includes(path) ? scope.tags.filter((t) => t !== path) : [...scope.tags, path];
    onChange({ ...scope, tags: next });
  }

  const folderButton = (folder: string | null, label: string, count: number) => (
    <li key={folder ?? ""}>
      <button
        type="button"
        onClick={() => onChange({ ...scope, folder })}
        title={folder ?? "alle Ordner"}
        className={`flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-sm ${scope.folder === folder ? "bg-sky-600/30 text-white" : "text-neutral-300 hover:bg-neutral-800"}`}
      >
        <span className="truncate">{label}</span>
        <span className="ml-auto shrink-0 font-mono text-xs text-neutral-500">{count}</span>
      </button>
    </li>
  );

  return (
    <nav className="flex min-h-0 flex-1 flex-col" aria-label="Katalog">
      {error && <p className="m-2 rounded bg-red-950/60 p-2 text-xs text-red-200">{error}</p>}
      <h2 className="px-3 pt-3 pb-1 text-xs font-semibold tracking-wider text-neutral-400 uppercase">
        Darktable-Ordner
      </h2>
      <ul className="max-h-[40%] min-h-16 overflow-y-auto px-2">
        {folders === null && !error && <li className="p-2 text-sm text-neutral-500">lädt …</li>}
        {folders && folderButton(null, "Alle Ordner", total)}
        {folders?.map((f) => folderButton(f.folder, shortFolder(f.folder), f.images))}
      </ul>

      <div className="flex items-center gap-2 border-t border-neutral-800 px-3 pt-3 pb-1">
        <h2 className="text-xs font-semibold tracking-wider text-neutral-400 uppercase">Tags</h2>
        <span className="ml-auto flex gap-1" role="group" aria-label="Tag-Verknüpfung">
          <button type="button" className={toggle(scope.match_all)} onClick={() => onChange({ ...scope, match_all: true })}>
            UND
          </button>
          <button type="button" className={toggle(!scope.match_all)} onClick={() => onChange({ ...scope, match_all: false })}>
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
                checked={scope.tags.includes(tag.path)}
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
        {tags.length === 0 && folders !== null && (
          <li className="p-2 text-sm text-neutral-500">Keine Tags im Katalog.</li>
        )}
      </ul>
    </nav>
  );
}
