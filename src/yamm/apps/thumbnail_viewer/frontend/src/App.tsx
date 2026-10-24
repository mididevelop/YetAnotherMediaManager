import { DirectoryPicker, SidebarLayout, SidebarToggle } from "@yamm/ui";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { catalogApi, catalogsApi, MISSING_LIST_URL, upscaleApi, versionApi } from "./api";
import { ActiveCatalog } from "./catalog";
import { AdminMenu } from "./components/AdminMenu";
import { CatalogSidebar } from "./components/CatalogSidebar";
import { CatalogSwitcher } from "./components/CatalogSwitcher";
import { CatalogView } from "./components/CatalogView";
import { DuplicateSidebar } from "./components/DuplicateSidebar";
import { DuplicateView } from "./components/DuplicateView";
import { FilterBar } from "./components/FilterBar";
import { FolderView } from "./components/FolderView";
import { PromptSidebar } from "./components/PromptSidebar";
import { PromptView } from "./components/PromptView";
import { SeriesDetectDialog } from "./components/SeriesDetectDialog";
import { ExportMenu } from "./components/ExportMenu";
import { UpscaleQueue } from "./components/UpscaleQueue";
import { filterKey, isUnfiltered, restore, savable } from "./filters";
import { load, loadValue, save } from "./storage";
import {
  DEFAULT_FILTERS,
  type CatalogFolder,
  type CatalogImage,
  type CatalogsState,
  type CatalogStats,
  type Cameras,
  type DuplicateFile,
  type DuplicateScope,
  type Filters,
  type PromptQuery,
  type Tag,
  type UpscaleOptions,
} from "./types";
import { confirmDialog, DialogHost } from "./components/Dialogs";

type Mode = "catalog" | "folders" | "prompts" | "duplicates";

const RECENT_KEY = "yamm.thumbnails.recent";
const RECENT_MAX = 8;
const RECENT_DELAY_MS = 1500;

const SCOPE_KEY = "yamm.thumbnails.duplicateScope";
const DEFAULT_SCOPE: DuplicateScope = { filters: DEFAULT_FILTERS, folders: [], recursive: true };

/** The stored duplicate scope; older versions stored one folder (in the filter or alone) and tags. */
function loadScope(): DuplicateScope {
  const stored = loadValue<Record<string, unknown> | null>(SCOPE_KEY, null);
  if (!stored) return DEFAULT_SCOPE;
  const recursive = stored.recursive !== false;
  if (stored.filters) {
    const filters = restore(stored.filters as Partial<Filters>);
    const folders = Array.isArray(stored.folders) ? (stored.folders as string[]) : filters.folder ? [filters.folder] : [];
    return { filters: { ...filters, folder: null }, folders, recursive };
  }
  return {
    filters: restore({ tags: (stored.tags as string[]) ?? [], match: stored.match_all === false ? "any" : "all" }),
    folders: stored.folder ? [stored.folder as string] : [],
    recursive,
  };
}

const DEFAULT_PROMPT_QUERY: PromptQuery = { q: "", favorites: false, linkedOnly: false, order: "newest" };

const tabClass = (active: boolean) =>
  `flex-1 py-2.5 text-sm font-medium ${active ? "border-b-2 border-sky-500 text-white" : "text-neutral-400 hover:text-neutral-200"}`;

export default function App() {
  const [mode, setMode] = useState<Mode>(() => loadValue<Mode>("yamm.thumbnails.mode", "catalog"));
  // the prompt list stays mounted once opened, so coming back keeps its pages and position
  const [promptsOpened, setPromptsOpened] = useState(mode === "prompts");
  // the catalog shows the images of a prompt opened from the prompt list: offer the way back
  const [backToPrompts, setBackToPrompts] = useState(false);
  const contentRef = useRef<HTMLDivElement>(null);
  const scrollPositions = useRef<Partial<Record<Mode, number>>>({});

  // every view starts at the top, only the prompt list returns to where it was left
  useLayoutEffect(() => {
    const content = contentRef.current;
    if (content) content.scrollTop = mode === "prompts" ? (scrollPositions.current.prompts ?? 0) : 0;
  }, [mode]);
  const [filters, setFilters] = useState<Filters>(() => load("yamm.thumbnails.filters", DEFAULT_FILTERS));
  // the filter before a series was opened, restored by "Zurück"
  const seriesReturn = useRef<Filters | null>(null);
  const [detectOpen, setDetectOpen] = useState(false);
  const [promptQuery, setPromptQuery] = useState<PromptQuery>(() =>
    load("yamm.thumbnails.prompts", DEFAULT_PROMPT_QUERY),
  );
  const [promptKey, setPromptKey] = useState(0);
  const [folder, setFolder] = useState<string | null>(() => loadValue<string | null>("yamm.thumbnails.folder", null));
  const [tileSize, setTileSize] = useState(() => loadValue("yamm.thumbnails.size", 200));
  const [tags, setTags] = useState<Tag[]>([]);
  const [folders, setFolders] = useState<CatalogFolder[]>([]);
  const [stats, setStats] = useState<CatalogStats | null>(null);
  const [cameras, setCameras] = useState<Cameras | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [upscaleOptions, setUpscaleOptions] = useState<UpscaleOptions | null>(null);
  const [upscaleKey, setUpscaleKey] = useState(0);
  const [upscaleDoneKey, setUpscaleDoneKey] = useState(0);
  const [maintenanceKey, setMaintenanceKey] = useState(0);
  const [duplicateScope, setDuplicateScope] = useState<DuplicateScope>(loadScope);
  const [catalogs, setCatalogs] = useState<CatalogsState | null>(null);
  const [version, setVersion] = useState<string | null>(null);
  // narrow screens: the sidebar is a drawer
  const [menuOpen, setMenuOpen] = useState(false);
  const closeMenu = useCallback(() => setMenuOpen(false), []);
  // wide screens: the sidebar hidden for more room (remembered per browser)
  const [sidebarHidden, setSidebarHidden] = useState(() => loadValue("yamm.thumbnails.sidebarHidden", false));
  function toggleSidebar() {
    setSidebarHidden(!sidebarHidden);
    save("yamm.thumbnails.sidebarHidden", !sidebarHidden);
  }

  useEffect(() => {
    versionApi
      .get()
      .then((v) => setVersion(v.version))
      .catch(() => setVersion(null));
  }, []);

  // the catalog in use; checked again when the tab gets the focus back, so a switch in
  // another tab is noticed (the response header makes the page reload)
  useEffect(() => {
    const refresh = () => {
      catalogsApi
        .state()
        .then(setCatalogs)
        .catch(() => setCatalogs(null));
    };
    refresh();
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, []);

  const [recentFilters, setRecentFilters] = useState<Partial<Filters>[]>(() =>
    loadValue<Partial<Filters>[]>(RECENT_KEY, []),
  );

  // remember a filter once it has stayed unchanged for a moment (not every keystroke)
  useEffect(() => {
    if (isUnfiltered(filters) || filters.similarTo || filters.contentLike || filters.series || filters.paths.length) return;
    const timer = setTimeout(() => {
      const entry = savable(filters);
      setRecentFilters((current) => {
        const next = [entry, ...current.filter((f) => filterKey(f) !== filterKey(entry))].slice(0, RECENT_MAX);
        save(RECENT_KEY, next);
        return next;
      });
    }, RECENT_DELAY_MS);
    return () => clearTimeout(timer);
  }, [filters]);
  const onUpscaleItemsDone = useCallback(() => setUpscaleDoneKey((k) => k + 1), []);

  const loadCatalogMeta = useCallback(() => {
    Promise.all([catalogApi.tags(), catalogApi.folders(), catalogApi.stats(), catalogApi.cameras()])
      .then(([t, f, s, c]) => {
        setTags(t);
        setFolders(f);
        setStats(s);
        setCameras(c);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(loadCatalogMeta, [loadCatalogMeta]);

  useEffect(() => {
    upscaleApi.options().then(setUpscaleOptions).catch((e: Error) => setError(e.message));
  }, []);

  // an import adds images (and their prompts) and queues a check + thumbnail run
  const onImported = useCallback(() => {
    loadCatalogMeta();
    setReloadKey((k) => k + 1);
    setMaintenanceKey((k) => k + 1);
    setPromptKey((k) => k + 1);
  }, [loadCatalogMeta]);

  const onPromptsImported = useCallback(() => {
    setReloadKey((k) => k + 1);
    setPromptKey((k) => k + 1);
  }, []);

  const updatePromptQuery = useCallback((patch: Partial<PromptQuery>) => {
    setPromptQuery((current) => {
      const next = { ...current, ...patch };
      save("yamm.thumbnails.prompts", next);
      return next;
    });
  }, []);

  const onMaintenanceChanged = useCallback(() => {
    loadCatalogMeta();
    setReloadKey((k) => k + 1);
  }, [loadCatalogMeta]);

  const updateFilters = useCallback((patch: Partial<Filters>) => {
    setFilters((current) => {
      const next = { ...current, ...patch };
      save("yamm.thumbnails.filters", next);
      return next;
    });
  }, []);

  function toggleTag(path: string) {
    updateFilters({
      tags: filters.tags.includes(path) ? filters.tags.filter((t) => t !== path) : [...filters.tags, path],
    });
  }

  /** Run a tag mutation; on success replace the tree and keep filters consistent. */
  async function mutateTags(action: () => Promise<Tag[]>, fixFilter?: (tags: string[]) => string[]) {
    try {
      setError(null);
      setTags(await action());
      if (fixFilter) {
        const next = fixFilter(filters.tags);
        if (next.join("\n") !== filters.tags.join("\n")) updateFilters({ tags: next });
      }
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  }

  const createTag = (path: string) => mutateTags(() => catalogApi.createTag(path));

  const renameTag = (tag: Tag, name: string) => {
    const parent = tag.path.includes("|") ? tag.path.slice(0, tag.path.lastIndexOf("|") + 1) : "";
    const renamed = parent + name;
    return mutateTags(
      () => catalogApi.renameTag(tag.id, name),
      (paths) =>
        paths.map((p) => (p === tag.path || p.startsWith(`${tag.path}|`) ? renamed + p.slice(tag.path.length) : p)),
    ).then((ok) => {
      if (ok) setReloadKey((k) => k + 1); // tile tag labels change
      return ok;
    });
  };

  async function deleteTag(tag: Tag) {
    const sub = tags.filter((t) => t.path.startsWith(`${tag.path}|`)).length;
    const msg = `Tag „${tag.path}“${sub ? ` mit ${sub} Unter-Tag(s)` : ""} löschen? Er wird von ${tag.total} Bild(ern) entfernt.`;
    if (!(await confirmDialog(msg, { title: "Tag löschen", confirmLabel: "Löschen", danger: true }))) return;
    void mutateTags(
      () => catalogApi.deleteTag(tag.id),
      (paths) => paths.filter((p) => p !== tag.path && !p.startsWith(`${tag.path}|`)),
    ).then((ok) => ok && setReloadKey((k) => k + 1));
  }

  function changeMode(next: Mode) {
    if (next !== mode) scrollPositions.current[mode] = contentRef.current?.scrollTop ?? 0;
    if (next === "prompts") setPromptsOpened(true);
    setMode(next);
    setMenuOpen(false);
    save("yamm.thumbnails.mode", next);
  }

  function changeScope(next: DuplicateScope) {
    setDuplicateScope(next);
    save(SCOPE_KEY, { ...next, filters: savable(next.filters) });
  }

  /** Open the duplicate scan with this filter (from the catalog). */
  function scanDuplicates(patch: Partial<Filters>) {
    // the scan compares images; a search by content only ranks them
    const { folder, ...rest } = patch;
    const scope = { ...DEFAULT_FILTERS, ...rest, similarTo: null, content: "", contentLike: null };
    changeScope({ filters: scope, folders: folder ? [folder] : [], recursive: duplicateScope.recursive });
    changeMode("duplicates");
  }

  /** Show exactly these files in the catalog (a duplicate group), other filters reset. */
  function showFiles(paths: string[]) {
    updateFilters({
      ...DEFAULT_FILTERS,
      order: filters.order,
      rejected: true,
      missing: "show",
      stackSeries: false,
      paths,
    });
    changeMode("catalog");
  }

  /** Show all images of a series (rejected and missing ones included); "Zurück" restores the filter. */
  function openSeries(series: { id: number; name: string }) {
    if (!filters.series) seriesReturn.current = filters;
    updateFilters({ ...DEFAULT_FILTERS, order: filters.order, rejected: true, missing: "show", series });
    changeMode("catalog");
  }

  function closeSeries() {
    const before = seriesReturn.current;
    seriesReturn.current = null;
    updateFilters(before ? { ...before, series: null } : { series: null });
  }

  /** Show the images visually similar to `image` (other filters reset, like for prompts). */
  const showSimilar = useCallback(
    (image: Pick<CatalogImage, "id" | "filename" | "folder">) => {
      updateFilters({
        ...DEFAULT_FILTERS,
        order: filters.order,
        maxDistance: filters.maxDistance,
        similarTo: { id: image.id, name: image.filename, folder: image.folder },
      });
    },
    [updateFilters, filters.order, filters.maxDistance],
  );

  /** Rank the filtered images by their content's likeness to `image` (the filters stay). */
  function showSimilarContent(image: CatalogImage) {
    updateFilters({ content: "", contentLike: { id: image.id, name: image.filename }, similarTo: null, series: null });
  }

  function showSimilarFile(file: DuplicateFile) {
    showSimilar({ id: file.image_id, filename: file.name, folder: file.path.slice(0, file.path.lastIndexOf("/")) });
    changeMode("catalog");
  }

  /**
   * Show the catalog images generated from one prompt text: all other filters are reset
   * (only the sort order stays), rejected and missing images included, so exactly the
   * counted images appear.
   */
  function showPromptImages(hash: string, label: string, fromPrompts = false) {
    setBackToPrompts(fromPrompts);
    updateFilters({
      ...DEFAULT_FILTERS,
      order: filters.order,
      rejected: true,
      missing: "show",
      stackSeries: false,
      promptHash: hash,
      promptLabel: label,
    });
    changeMode("catalog");
  }

  function openFolder(path: string) {
    setFolder(path);
    save("yamm.thumbnails.folder", path);
    changeMode("folders");
  }

  const sidebar = (
    <>
      <div className="flex border-b border-neutral-800" role="tablist">
        <button type="button" role="tab" aria-selected={mode === "catalog"} className={tabClass(mode === "catalog")} onClick={() => changeMode("catalog")}>
          Katalog
        </button>
        <button type="button" role="tab" aria-selected={mode === "folders"} className={tabClass(mode === "folders")} onClick={() => changeMode("folders")}>
          Ordner
        </button>
        <button type="button" role="tab" aria-selected={mode === "prompts"} className={tabClass(mode === "prompts")} onClick={() => changeMode("prompts")}>
          Prompts
        </button>
        <button type="button" role="tab" aria-selected={mode === "duplicates"} className={tabClass(mode === "duplicates")} onClick={() => changeMode("duplicates")}>
          Duplikate
        </button>
      </div>
      {mode === "duplicates" ? (
        <DuplicateSidebar folders={folders} tags={tags} scope={duplicateScope} onChange={changeScope} />
      ) : mode === "prompts" ? (
        <PromptSidebar onImported={onPromptsImported} />
      ) : mode === "catalog" ? (
        <CatalogSidebar
          tags={tags}
          folders={folders}
          selectedTags={filters.tags}
          folder={filters.folder}
          onToggleTag={toggleTag}
          onFolder={(f) => updateFilters({ folder: f })}
          onCreateTag={createTag}
          onRenameTag={renameTag}
          onDeleteTag={(tag) => void deleteTag(tag)}
          onImported={onImported}
          darktableLibrary={stats?.darktable_library ?? null}
          filters={filters}
          recentFilters={recentFilters}
          onApplyFilters={(saved) => updateFilters(restore(saved))}
          onFiltersChange={updateFilters}
        />
      ) : (
        <DirectoryPicker
          selected={folder}
          onSelect={(path) => {
            setFolder(path);
            save("yamm.thumbnails.folder", path);
          }}
        />
      )}
    </>
  );

  return (
    <ActiveCatalog.Provider value={catalogs?.active ?? null}>
      <SidebarLayout sidebar={sidebar} open={menuOpen} onClose={closeMenu} contentRef={contentRef} collapsed={sidebarHidden}>
        <header className="z-30 flex flex-col gap-3 border-b border-neutral-800 bg-neutral-950/90 px-3 py-3 backdrop-blur sm:px-6 sm:py-4 md:sticky md:top-0">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <SidebarToggle
              open={menuOpen}
              onToggle={() => setMenuOpen(!menuOpen)}
              collapsed={sidebarHidden}
              onCollapse={toggleSidebar}
            />
            <h1 className="flex items-baseline gap-2 text-xl font-semibold">
              YAMM
              {version && (
                <span className="text-xs font-normal text-neutral-500">
                  {version}
                </span>
              )}
            </h1>
            {catalogs && <CatalogSwitcher state={catalogs} onState={setCatalogs} />}
            {mode === "catalog" && stats && (
              <span className="text-sm text-neutral-400">
                {stats.images.toLocaleString("de-DE")} Bilder · {stats.tags} Tags
                {stats.missing > 0 && (
                  <>
                    {" · "}
                    <button
                      type="button"
                      onClick={() => updateFilters({ missing: "only" })}
                      className="text-red-300 hover:text-red-200"
                      title="Fehlende Bilder anzeigen"
                    >
                      {stats.missing === 1 ? "1 Bild fehlt" : `${stats.missing.toLocaleString("de-DE")} Bilder fehlen`}
                    </button>{" "}
                    <a
                      href={MISSING_LIST_URL}
                      target="_blank"
                      rel="noreferrer"
                      className="text-xs text-neutral-500 hover:text-neutral-300"
                      title="Darktable-Pfade der fehlenden Bilder (zum Entfernen in Darktable)"
                    >
                      (Liste)
                    </a>
                  </>
                )}
                {stats.damaged > 0 && (
                  <>
                    {" · "}
                    <button
                      type="button"
                      onClick={() => updateFilters({ damaged: true })}
                      className="text-amber-300 hover:text-amber-200"
                      title="Bilder mit abgeschnittener oder nicht lesbarer Datei anzeigen"
                    >
                      {stats.damaged.toLocaleString("de-DE")} beschädigt
                    </button>
                  </>
                )}
              </span>
            )}
            <div className="ml-auto flex items-center gap-2 sm:gap-3">
              {(mode === "catalog" || mode === "folders") && (
                <label className="hidden items-center gap-2 text-sm text-neutral-400 sm:flex" title="Kachelgröße">
                  <span className="hidden 2xl:inline">Größe</span>
                  <input
                    type="range"
                    min={120}
                    max={400}
                    step={20}
                    value={tileSize}
                    onChange={(e) => {
                      setTileSize(Number(e.target.value));
                      save("yamm.thumbnails.size", Number(e.target.value));
                    }}
                    className="w-20 accent-sky-500 2xl:w-28"
                    aria-label="Kachelgröße"
                  />
                </label>
              )}
              <UpscaleQueue refreshKey={upscaleKey} onOpenFolder={openFolder} onItemsDone={onUpscaleItemsDone} />
              <AdminMenu
                maintenanceKey={maintenanceKey}
                onMaintenanceChanged={onMaintenanceChanged}
                view={
                  mode === "catalog"
                    ? (close) => (
                        <ExportMenu
                          menu
                          target={{ filter: filters }}
                          scope="alle Bilder des aktuellen Filters"
                          onChosen={close}
                        />
                      )
                    : undefined
                }
              />
            </div>
          </div>
          {mode === "catalog" && stats && stats.unreachable.length > 0 && (
            <div
              role="alert"
              className="rounded-lg border border-amber-800 bg-amber-950/40 px-4 py-2 text-sm text-amber-100"
            >
              <p>
                ⚠ {stats.unreachable.length === 1 ? "Ein Ordner ist" : `${stats.unreachable.length} Ordner sind`} nicht
                erreichbar – die Bilder darin gelten als fehlend, die Dateien sind vermutlich in Ordnung:
              </p>
              <ul className="my-1 ml-5 list-disc">
                {stats.unreachable.map((u) => (
                  <li key={u.path}>
                    <code className="font-mono">{u.path}</code> ({u.images.toLocaleString("de-DE")} Bilder)
                  </li>
                ))}
              </ul>
              <p className="text-xs text-amber-200/80">
                {stats.in_container ? (
                  <>
                    YAMM läuft im Container: den Ordner in <code>docker-compose.override.yml</code> unter{" "}
                    <code>volumes</code> mit demselben Pfad eintragen (z. B.{" "}
                    <code>- {stats.unreachable[0].path}:{stats.unreachable[0].path}</code>), dann{" "}
                    <code>docker compose --profile app up -d</code> und „Prüfen &amp; Vorschaubilder“.
                  </>
                ) : (
                  <>Ist das Laufwerk verbunden? Danach „Prüfen &amp; Vorschaubilder“ ausführen.</>
                )}
              </p>
            </div>
          )}
          {mode === "catalog" && (
            <FilterBar
              filters={filters}
              cameras={cameras}
              contentSearch={stats?.semantic_search ?? false}
              onChange={updateFilters}
              onReset={() => updateFilters(DEFAULT_FILTERS)}
              actions={
                <>
                  <button
                    type="button"
                    onClick={() => scanDuplicates(filters)}
                    className="rounded-md border border-neutral-700 px-2 py-1 text-xs text-neutral-200 hover:bg-neutral-800"
                    title={
                      filters.series
                        ? "Die Bilder dieser Serie untereinander auf Duplikate prüfen"
                        : "Duplikat-Scan mit dem aktuellen Filter vorbereiten"
                    }
                  >
                    ⧉ Duplikate prüfen
                  </button>
                  {!filters.series && (
                    <button
                      type="button"
                      onClick={() => setDetectOpen(true)}
                      className="rounded-md border border-neutral-700 px-2 py-1 text-xs text-neutral-200 hover:bg-neutral-800"
                      title="Serienbilder und KI-Batches unter den gefilterten Bildern finden und als Serie zusammenfassen"
                    >
                      ▤ Serien erkennen
                    </button>
                  )}
                </>
              }
            />
          )}
          {mode === "duplicates" && (
            <FilterBar
              filters={duplicateScope.filters}
              cameras={cameras}
              onChange={(patch) =>
                changeScope({ ...duplicateScope, filters: { ...duplicateScope.filters, ...patch } })
              }
              onReset={() => changeScope(DEFAULT_SCOPE)}
              stackTitle={
                "An: von jeder Serie nur ein Bild (das Titelbild) vergleichen – fast gleiche Serienbilder gelten nicht als " +
                "Duplikate · Aus: alle Bilder einzeln vergleichen"
              }
            />
          )}
          {error && <p className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>}
        </header>

        <main className="px-3 py-4 sm:px-6 sm:py-5">
          {mode === "catalog" && backToPrompts && filters.promptHash && (
            <button
              type="button"
              onClick={() => {
                setBackToPrompts(false);
                changeMode("prompts");
              }}
              className="mb-3 rounded-md border border-sky-800 px-3 py-1.5 text-sm text-sky-200 hover:bg-sky-900/50"
            >
              ← Zurück zu den Prompts
            </button>
          )}
          {mode === "catalog" ? (
            <CatalogView
              filters={filters}
              tileSize={tileSize}
              reloadKey={reloadKey}
              tags={tags}
              onTag={(path) => !filters.tags.includes(path) && toggleTag(path)}
              onTagsChanged={setTags}
              upscaleOptions={upscaleOptions}
              onUpscaleStarted={() => setUpscaleKey((k) => k + 1)}
              upscaleDoneKey={upscaleDoneKey}
              onShowPromptImages={showPromptImages}
              onSimilar={showSimilar}
              onSimilarContent={stats?.semantic_search ? showSimilarContent : undefined}
              onScanDuplicates={(folder) => scanDuplicates({ folder })}
              onCatalogChanged={loadCatalogMeta}
              onOpenSeries={openSeries}
              onCloseSeries={closeSeries}
            />
          ) : mode === "duplicates" ? (
            <DuplicateView
              scope={duplicateScope}
              onShowGroup={showFiles}
              onSimilar={showSimilarFile}
              onCatalogChanged={onMaintenanceChanged}
            />
          ) : mode === "prompts" ? null : (
            <FolderView folder={folder} tileSize={tileSize} onImported={onImported} />
          )}
          {promptsOpened && (
            <div hidden={mode !== "prompts"}>
              <PromptView
                query={promptQuery}
                onQuery={updatePromptQuery}
                reloadKey={promptKey}
                onShowImages={(hash, label) => showPromptImages(hash, label, true)}
              />
            </div>
          )}
        </main>
      </SidebarLayout>
      {detectOpen && (
        <SeriesDetectDialog
          filters={filters}
          onClose={() => setDetectOpen(false)}
          onApplied={() => setReloadKey((k) => k + 1)}
        />
      )}
      <DialogHost />
    </ActiveCatalog.Provider>
  );
}
