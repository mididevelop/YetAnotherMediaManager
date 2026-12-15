import { useWatch } from "../hooks/useWatch";
import type { Collections } from "../hooks/useCollections";
import type { CatalogFolder, CatalogJob, Filters, Tag } from "../types";
import { CollectionsPanel } from "./CollectionsPanel";
import { FolderTree } from "./FolderTree";
import { FoldHeading, useFolded } from "./Fold";
import { TagMatch } from "./TagMatch";
import { TagTree } from "./TagTree";
import { WatchPanel } from "./WatchPanel";

interface Props {
  tags: Tag[];
  folders: CatalogFolder[];
  selectedTags: string[];
  /** tags whose images the filter leaves out */
  excludedTags: string[];
  folder: string | null;
  onToggleTag: (path: string) => void;
  onExcludeTag: (path: string) => void;
  onFolder: (folder: string | null) => void;
  onCreateTag: (path: string) => Promise<boolean>;
  onRenameTag: (tag: Tag, name: string) => Promise<boolean>;
  onDeleteTag: (tag: Tag) => void;
  onTagSynonyms: (tag: Tag, synonyms: string[]) => Promise<boolean>;
  onMergeTag: (tag: Tag, into: string) => Promise<boolean>;
  onImported: (job: CatalogJob) => void;
  /** number of tags of the catalog (`null`: still loading) */
  tagCount: number | null;
  filters: Filters;
  recentFilters: Partial<Filters>[];
  onApplyFilters: (filters: Partial<Filters>) => void;
  collections: Collections;
  onOpenAlbum: (album: { id: number; name: string }) => void;
  onCloseAlbum: () => void;
  /** Change the tag combination (UND/ODER, sub-tags). */
  onFiltersChange: (patch: Partial<Filters>) => void;
}

const shortFolder = (folder: string) => folder.split("/").filter(Boolean).slice(-2).join("/");

export function CatalogSidebar({
  tags,
  folders,
  selectedTags,
  excludedTags,
  folder,
  onToggleTag,
  onExcludeTag,
  onFolder,
  onCreateTag,
  onRenameTag,
  onDeleteTag,
  onTagSynonyms,
  onMergeTag,
  onImported,
  tagCount,
  filters,
  recentFilters,
  onApplyFilters,
  collections,
  onOpenAlbum,
  onCloseAlbum,
  onFiltersChange,
}: Props) {
  const watch = useWatch(onImported);
  const [foldersFolded, toggleFolders] = useFolded("folders");
  const [tagsFolded, toggleTags] = useFolded("tags");
  // a folded section gives its room to the others: with the tags folded, the folders
  // take the rest of the column
  const foldersSize = tagsFolded ? "min-h-0 flex-1" : "max-h-[30%] shrink-0";
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <CollectionsPanel
        filters={filters}
        recent={recentFilters}
        collections={collections}
        onApply={onApplyFilters}
        onOpenAlbum={onOpenAlbum}
        onCloseAlbum={onCloseAlbum}
      />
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
        <div hidden={foldersFolded}>
          <FolderTree folders={folders} selected={folder} onSelect={onFolder} filterable />
        </div>
      </section>
      <WatchPanel watch={watch} />
      <div className="flex items-center gap-2 px-3 pt-3 pb-2">
        <FoldHeading folded={tagsFolded} onToggle={toggleTags}>
          Tags
          {tagCount !== null && (
            <span className="ml-1 font-normal tracking-normal text-neutral-600">{tagCount.toLocaleString("de-DE")}</span>
          )}
          {tagsFolded && selectedTags.length > 0 && (
            <span className="ml-1 font-normal tracking-normal normal-case text-sky-300">· {selectedTags.length} gewählt</span>
          )}
          {tagsFolded && excludedTags.length > 0 && (
            <span className="ml-1 font-normal tracking-normal normal-case text-red-300">
              · {excludedTags.length} ausgeschlossen
            </span>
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
          excluded={excludedTags}
          onExclude={onExcludeTag}
          onCreate={onCreateTag}
          onRename={onRenameTag}
          onDelete={onDeleteTag}
          onSynonyms={onTagSynonyms}
          onMerge={onMergeTag}
        />
      )}
    </div>
  );
}
