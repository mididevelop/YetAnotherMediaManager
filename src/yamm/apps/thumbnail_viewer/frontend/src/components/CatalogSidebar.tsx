import type { CatalogFolder, CatalogJob, Filters, Tag } from "../types";
import { CollectionsPanel } from "./CollectionsPanel";
import { DarktableImport } from "./ImportControls";
import { TagMatch } from "./TagMatch";
import { TagTree } from "./TagTree";

interface Props {
  tags: Tag[];
  folders: CatalogFolder[];
  selectedTags: string[];
  folder: string | null;
  onToggleTag: (path: string) => void;
  onFolder: (folder: string | null) => void;
  onCreateTag: (path: string) => Promise<boolean>;
  onRenameTag: (tag: Tag, name: string) => Promise<boolean>;
  onDeleteTag: (tag: Tag) => void;
  onImported: (job: CatalogJob) => void;
  /** Darktable database the import reads (``<Darktable> Library``). */
  darktableLibrary: string | null;
  filters: Filters;
  recentFilters: Partial<Filters>[];
  onApplyFilters: (filters: Partial<Filters>) => void;
  /** Change the tag combination (UND/ODER, sub-tags). */
  onFiltersChange: (patch: Partial<Filters>) => void;
}

const shortFolder = (folder: string) => folder.split("/").filter(Boolean).slice(-2).join("/");

export function CatalogSidebar({
  tags,
  folders,
  selectedTags,
  folder,
  onToggleTag,
  onFolder,
  onCreateTag,
  onRenameTag,
  onDeleteTag,
  onImported,
  darktableLibrary,
  filters,
  recentFilters,
  onApplyFilters,
  onFiltersChange,
}: Props) {
  const total = folders.reduce((sum, f) => sum + f.images, 0);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <CollectionsPanel filters={filters} recent={recentFilters} onApply={onApplyFilters} />
      <section className="max-h-[30%] shrink-0 overflow-y-auto border-b border-neutral-800 p-2">
        <h3 className="px-1 pb-1 text-xs font-semibold tracking-wider text-neutral-500 uppercase">Katalog-Ordner</h3>
        <ul className="text-sm">
          {[{ folder: null, images: total }, ...folders].map((f) => (
            <li key={f.folder ?? "*"}>
              <button
                type="button"
                onClick={() => onFolder(f.folder)}
                title={f.folder ?? "Alle Ordner"}
                className={`flex w-full items-center gap-2 rounded-md px-2 py-1 text-left ${folder === f.folder ? "bg-sky-600/25 text-white" : "text-neutral-300 hover:bg-neutral-800"}`}
              >
                <span className="truncate">{f.folder ? shortFolder(f.folder) : "Alle Ordner"}</span>
                <span className="ml-auto font-mono text-xs text-neutral-500">{f.images}</span>
              </button>
            </li>
          ))}
        </ul>
      </section>
      <div className="flex items-center gap-2 px-4 pt-3 pb-2">
        <h3 className="text-xs font-semibold tracking-wider text-neutral-500 uppercase">Tags</h3>
        <TagMatch filters={filters} onChange={onFiltersChange} />
      </div>
      <TagTree
        tags={tags}
        selected={selectedTags}
        onToggle={onToggleTag}
        onCreate={onCreateTag}
        onRename={onRenameTag}
        onDelete={onDeleteTag}
      />
      <DarktableImport library={darktableLibrary} onImported={onImported} />
    </div>
  );
}
