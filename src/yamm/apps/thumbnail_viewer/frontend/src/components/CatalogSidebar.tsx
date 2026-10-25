import { useWatch } from "../hooks/useWatch";
import type { CatalogFolder, CatalogJob, Filters, Tag } from "../types";
import { CollectionsPanel } from "./CollectionsPanel";
import { FoldHeading, useFolded } from "./Fold";
import { DarktableImport } from "./ImportControls";
import { TagMatch } from "./TagMatch";
import { TagTree } from "./TagTree";
import { WatchPanel } from "./WatchPanel";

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
  const watch = useWatch(onImported);
  const [foldersFolded, toggleFolders] = useFolded("folders");
  const [tagsFolded, toggleTags] = useFolded("tags");
  // a folded section gives its room to the others: with the tags folded, the folders
  // take the rest of the column
  const foldersSize = tagsFolded ? "min-h-0 flex-1" : "max-h-[30%] shrink-0";
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <CollectionsPanel filters={filters} recent={recentFilters} onApply={onApplyFilters} />
      <section
        className={`${foldersFolded ? "shrink-0" : foldersSize} overflow-y-auto border-b border-neutral-800 p-2`}
        aria-label="Katalog-Ordner"
      >
        <div className="px-1 pb-1">
          <FoldHeading folded={foldersFolded} onToggle={toggleFolders}>
            Katalog-Ordner
            {foldersFolded && folder && (
              <span className="ml-1 font-normal tracking-normal normal-case text-sky-300">· {shortFolder(folder)}</span>
            )}
          </FoldHeading>
        </div>
        <ul className="text-sm" hidden={foldersFolded}>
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
      <WatchPanel watch={watch} />
      <div className="flex items-center gap-2 px-3 pt-3 pb-2">
        <FoldHeading folded={tagsFolded} onToggle={toggleTags}>
          Tags
          {tagsFolded && selectedTags.length > 0 && (
            <span className="ml-1 font-normal tracking-normal normal-case text-sky-300">· {selectedTags.length} gewählt</span>
          )}
        </FoldHeading>
        {!tagsFolded && <TagMatch filters={filters} onChange={onFiltersChange} />}
      </div>
      {tagsFolded ? (
        <div className="flex-1" />
      ) : (
        <TagTree
          tags={tags}
          selected={selectedTags}
          onToggle={onToggleTag}
          onCreate={onCreateTag}
          onRename={onRenameTag}
          onDelete={onDeleteTag}
        />
      )}
      <DarktableImport library={darktableLibrary} onImported={onImported} />
    </div>
  );
}
