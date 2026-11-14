import { useState } from "react";
import { seriesApi } from "../api";
import { useWatch } from "../hooks/useWatch";
import type { CatalogFolder, CatalogJob, Filters, Tag } from "../types";
import { CollectionsPanel } from "./CollectionsPanel";
import { confirmDialog } from "./Dialogs";
import { FolderTree } from "./FolderTree";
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
  onTagSynonyms: (tag: Tag, synonyms: string[]) => Promise<boolean>;
  onMergeTag: (tag: Tag, into: string) => Promise<boolean>;
  onImported: (job: CatalogJob) => void;
  /** Darktable database the import reads (``<Darktable> Library``). */
  darktableLibrary: string | null;
  filters: Filters;
  recentFilters: Partial<Filters>[];
  onApplyFilters: (filters: Partial<Filters>) => void;
  /** Change the tag combination (UND/ODER, sub-tags). */
  onFiltersChange: (patch: Partial<Filters>) => void;
  /** Series were made of a folder: reload the images. */
  onSeriesMade: () => void;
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
  onTagSynonyms,
  onMergeTag,
  onImported,
  darktableLibrary,
  filters,
  recentFilters,
  onApplyFilters,
  onFiltersChange,
  onSeriesMade,
}: Props) {
  const watch = useWatch(onImported);
  const [subfolders, setSubfolders] = useState(false);
  const [seriesNote, setSeriesNote] = useState<string | null>(null);

  async function folderAsSeries(path: string) {
    const what = subfolders ? "und jeden Unterordner jeweils" : "";
    const ok = await confirmDialog(
      `Die Bilder von ${path} ${what} als Serie zusammenfassen? Sie verlassen ihre bisherigen Serien; die Reihenfolge folgt dem Dateinamen.`,
    );
    if (!ok) return;
    try {
      const { count } = await seriesApi.fromFolder(path, subfolders);
      setSeriesNote(count === 0 ? "Keine Serie angelegt (weniger als zwei Bilder)." : `${count} Serie(n) angelegt.`);
      onSeriesMade();
    } catch (err) {
      setSeriesNote(err instanceof Error ? err.message : String(err));
    }
  }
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
        <div hidden={foldersFolded}>
          <FolderTree folders={folders} selected={folder} onSelect={onFolder} />
          {folder && (
            <div className="mt-2 space-y-1 border-t border-neutral-800 px-1 pt-2 text-xs text-neutral-400">
              <button
                type="button"
                onClick={() => void folderAsSeries(folder)}
                title="Alle Bilder des gewählten Ordners zu einer Serie zusammenfassen"
                className="rounded-md border border-neutral-700 px-2 py-1 text-neutral-200 hover:bg-neutral-800"
              >
                Ordner als Serie
              </button>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={subfolders} onChange={(e) => setSubfolders(e.target.checked)} />
                je Unterordner eine Serie
              </label>
              {seriesNote && <p role="status">{seriesNote}</p>}
            </div>
          )}
        </div>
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
          onSynonyms={onTagSynonyms}
          onMerge={onMergeTag}
        />
      )}
      <DarktableImport library={darktableLibrary} onImported={onImported} />
    </div>
  );
}
