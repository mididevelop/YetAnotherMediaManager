import { DirectoryPicker, SidebarLayout, SidebarToggle } from "@yamm/ui";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { catalogsApi, gpsApi, upscaleApi } from "./api";
import { ActiveCatalog, hasFeature, SetVariantFolder } from "./catalog";
import { AdminMenu } from "./components/AdminMenu";
import { CatalogSidebar } from "./components/CatalogSidebar";
import type { FolderViewCommand } from "./components/CatalogFolderMenu";
import { CatalogCounts, UnreachableNotice } from "./components/CatalogStatus";
import { CatalogSwitcher } from "./components/CatalogSwitcher";
import { CatalogView } from "./components/CatalogView";
import { DialogHost } from "./components/Dialogs";
import { ExportMenu } from "./components/ExportMenu";
import { FilterActions } from "./components/FilterActions";
import { DarktableImport } from "./components/ImportControls";
import { FilterBar } from "./components/FilterBar";
import { JobsButton } from "./components/JobsButton";
import { ModeTabs } from "./components/ModeTabs";
import { TasteButton } from "./components/TasteButton";
import { TileSizeSlider } from "./components/TileSizeSlider";
import { UpscaleQueue } from "./components/UpscaleQueue";
import { restore } from "./filters";
import { useCatalogFilters } from "./hooks/useCatalogFilters";
import { useCollections } from "./hooks/useCollections";
import { useCatalogMeta, useTagActions } from "./hooks/useCatalogMeta";
import { DEFAULT_SCOPE, useDuplicateScope } from "./hooks/useDuplicateScope";
import { useCatalogs, useVersion } from "./hooks/useServerInfo";
import { AboutButton } from "./components/AboutButton";
import { type Mode, useViewMode } from "./hooks/useViewMode";
import { load, loadValue, save } from "./storage";
import {
  ANY_RATING,
  DEFAULT_FILTERS,
  DEFAULT_SERIES_QUERY,
  type Filters,
  type PromptQuery,
  type SeriesIssueCounts,
  type SeriesQuery,
  type UpscaleOptions,
} from "./types";
import type { NameQuery } from "./names";
import { lazyNamed } from "./lazyNamed";
import { SlideshowProvider } from "./slideshow/useSlideshow";

// loaded on first use (keeps the main bundle small)
const DuplicateSidebar = lazyNamed(() => import("./components/DuplicateSidebar"), "DuplicateSidebar");
const DuplicateView = lazyNamed(() => import("./components/DuplicateView"), "DuplicateView");
const FolderView = lazyNamed(() => import("./components/FolderView"), "FolderView");
const PromptSidebar = lazyNamed(() => import("./components/PromptSidebar"), "PromptSidebar");
const PromptView = lazyNamed(() => import("./components/PromptView"), "PromptView");
const NamesView = lazyNamed(() => import("./components/NamesView"), "NamesView");
const ArtistsView = lazyNamed(() => import("./components/ArtistsView"), "ArtistsView");
const ZipExportDialog = lazyNamed(() => import("./components/ZipExportDialog"), "ZipExportDialog");
const TopicsView = lazyNamed(() => import("./components/TopicsView"), "TopicsView");
// Leaflet only once the map is opened
const MapView = lazyNamed(() => import("./components/MapView"), "MapView");
const SeriesDetectDialog = lazyNamed(() => import("./components/SeriesDetectDialog"), "SeriesDetectDialog");
const SeriesSidebar = lazyNamed(() => import("./components/SeriesSidebar"), "SeriesSidebar");
const SeriesView = lazyNamed(() => import("./components/SeriesView"), "SeriesView");

const DEFAULT_PROMPT_QUERY: PromptQuery = { q: "", favorites: false, linkedOnly: false, order: "newest" };


/** The overview the catalog was entered from, to return to. */
type BackTo = "prompts" | "series" | "topics" | "artists" | "works";

export default function App() {
  const contentRef = useRef<HTMLDivElement>(null);
  const view = useViewMode(contentRef);
  const { mode } = view;
  // narrow screens: the sidebar is a drawer
  const [menuOpen, setMenuOpen] = useState(false);
  const closeMenu = useCallback(() => setMenuOpen(false), []);
  // wide screens: the sidebar hidden for more room (remembered per browser)
  const [sidebarHidden, setSidebarHidden] = useState(() => loadValue("yamm.thumbnails.sidebarHidden", false));
  function toggleSidebar() {
    setSidebarHidden(!sidebarHidden);
    save("yamm.thumbnails.sidebarHidden", !sidebarHidden);
  }

  function changeMode(next: Mode) {
    view.change(next);
    setMenuOpen(false);
  }

  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const reloadImages = useCallback(() => setReloadKey((k) => k + 1), []);

  const catalog = useCatalogFilters(() => changeMode("catalog"));
  const { filters, update: updateFilters } = catalog;
  // the view the catalog's images were opened from: the prompt list offers a way back, closing
  // the series, topic or last artist/work filter returns to its overview
  const [backTo, setBackTo] = useState<BackTo | null>(null);
  // forget one way back (the others stay: a series opened on the way keeps the way to the prompts)
  const forgetBackTo = useCallback((which: BackTo) => setBackTo((now) => (now === which ? null : now)), []);
  // the overview is entered again by that way: it scrolls to where it was left
  const returningToCards = useRef(false);
  // the folder of the artist opened from the overview, shown in the catalog's folder tree
  const [revealFolder, setRevealFolder] = useState<string | null>(null);
  // the sidebar's place for the overview's letter bar
  const [letterSlot, setLetterSlot] = useState<HTMLDivElement | null>(null);
  const [detectOpen, setDetectOpen] = useState(false);
  // the filter whose images are packed into an exchange zip (⚙ menu)
  const [zipFilter, setZipFilter] = useState<Filters | null>(null);
  // the list the tab "Namen" shows first when opened from the artists (forgotten on leaving it)
  const [namesQuery, setNamesQuery] = useState<Partial<NameQuery> | undefined>(undefined);
  const meta = useCatalogMeta(setError);
  const collections = useCollections();
  // catalog images per folder: marks imported folders in the folder view
  const catalogFolders = useMemo(() => new Map(meta.folders.map((f) => [f.folder, f.images])), [meta.folders]);
  const { tags, stats } = meta;
  const tagActions = useTagActions({
    tags,
    setTags: meta.setTags,
    filterTags: filters.tags,
    excludedTags: filters.excludeTags,
    filterArtists: filters.artists,
    filterWorks: filters.works,
    onFilterTags: (patch) => updateFilters(patch),
    onImagesChanged: reloadImages,
    onError: setError,
  });
  const duplicates = useDuplicateScope();

  const [promptQuery, setPromptQuery] = useState<PromptQuery>(() =>
    load("yamm.thumbnails.prompts", DEFAULT_PROMPT_QUERY),
  );
  const [promptKey, setPromptKey] = useState(0);
  const [seriesQuery, setSeriesQuery] = useState<SeriesQuery>(() => load("yamm.thumbnails.series", DEFAULT_SERIES_QUERY));
  const [seriesTotal, setSeriesTotal] = useState<number | null>(null);
  const [seriesKey, setSeriesKey] = useState(0);
  const [seriesIssues, setSeriesIssues] = useState<SeriesIssueCounts | null>(null);
  const [folder, setFolder] = useState<string | null>(() => loadValue<string | null>("yamm.thumbnails.folder", null));
  const [tileSize, setTileSize] = useState(() => loadValue("yamm.thumbnails.size", 200));
  const [upscaleOptions, setUpscaleOptions] = useState<UpscaleOptions | null>(null);
  const [upscaleKey, setUpscaleKey] = useState(0);
  const [upscaleDoneKey, setUpscaleDoneKey] = useState(0);
  const [maintenanceKey, setMaintenanceKey] = useState(0);
  const [catalogs, setCatalogs] = useCatalogs();
  const version = useVersion();

  // the upscale agent may start after the page: ask again while it is unavailable and
  // whenever the tab comes back, so the button does not stay locked until a reload
  const upscaleAvailable = upscaleOptions?.available ?? false;
  useEffect(() => {
    const load = () =>
      upscaleApi.options().then(setUpscaleOptions).catch((e: Error) => setError(e.message));
    load();
    if (upscaleAvailable) return;
    const timer = window.setInterval(load, 15000);
    const onVisible = () => document.visibilityState === "visible" && load();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [upscaleAvailable]);

  const onUpscaleItemsDone = useCallback(() => setUpscaleDoneKey((k) => k + 1), []);
  const { reload: reloadTagsAndFolders } = meta;
  const { reload: reloadCollections } = collections;
  // images came or left: counts of tags, folders and albums
  const reloadMeta = useCallback(() => {
    reloadTagsAndFolders();
    reloadCollections();
  }, [reloadTagsAndFolders, reloadCollections]);

  // an import adds images (and their prompts) and queues a check + thumbnail run
  const onImported = useCallback(() => {
    reloadMeta();
    reloadImages();
    setMaintenanceKey((k) => k + 1);
    setPromptKey((k) => k + 1);
  }, [reloadMeta, reloadImages]);

  // the file manager of the folder view moved or created folders: the tree, the shown
  // folder and the catalog's folders follow
  const [treeKey, setTreeKey] = useState(0);
  const onFilesChanged = useCallback(
    (path: string) => {
      setFolder(path);
      save("yamm.thumbnails.folder", path);
      setTreeKey((k) => k + 1);
      reloadMeta();
      reloadImages();
      // moved folders take their entry among the hidden ones along
      catalogsApi.state().then(setCatalogs).catch(() => undefined);
    },
    [reloadMeta, reloadImages, setCatalogs],
  );

  // a folder was deleted with everything in it: the catalog filter lets go of it, the
  // folder view shows its parent, everything else reloads as after an import (also
  // after a failed deletion, which may have taken some images along)
  const filteredFolder = filters.folder;
  const onFolderDeleted = useCallback(
    (path: string, gone: boolean) => {
      if (!gone) {
        onImported();
        return;
      }
      if (filteredFolder && (filteredFolder === path || filteredFolder.startsWith(`${path}/`))) {
        updateFilters({ folder: null });
      }
      onFilesChanged(path.slice(0, path.lastIndexOf("/")) || "/");
      onImported();
    },
    [filteredFolder, updateFilters, onFilesChanged, onImported],
  );

  // a folder's catalog images left the catalog (files untouched): the catalog filter
  // lets go of it, everything else reloads as after an import
  const onFolderRemoved = useCallback(
    (path: string) => {
      if (filteredFolder && (filteredFolder === path || filteredFolder.startsWith(`${path}/`))) {
        updateFilters({ folder: null });
      }
      onImported();
    },
    [filteredFolder, updateFilters, onImported],
  );

  // the catalog type may offer no prompts: no tab, an open prompt list goes to the catalog
  const promptsOffered = hasFeature(catalogs?.active, "prompts");
  const promptsHidden = catalogs !== null && !promptsOffered;
  useEffect(() => {
    if (promptsHidden && mode === "prompts") changeMode("catalog");
    // eslint-disable-next-line react-hooks/exhaustive-deps -- changeMode is stable enough
  }, [promptsHidden, mode]);
  // the same for the names
  const namesOffered = hasFeature(catalogs?.active, "name_tags");
  const namesHidden = catalogs !== null && !namesOffered;
  useEffect(() => {
    if (namesHidden && (mode === "names" || mode === "artists" || mode === "works")) changeMode("catalog");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [namesHidden, mode]);
  useEffect(() => {
    if (mode !== "names") setNamesQuery(undefined);
  }, [mode]);
  // the map only in catalog types with positions (spec: gps)
  const mapOffered = hasFeature(catalogs?.active, "gps");
  const mapHidden = catalogs !== null && !mapOffered;
  useEffect(() => {
    if (mapHidden && mode === "map") changeMode("catalog");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mapHidden, mode]);

  // folders hidden in the folder view of the catalog in use (spec: ordner-ausblenden)
  const hiddenDirs = catalogs?.active.hidden_dirs;
  const activeDatabase = catalogs?.active.database;
  const hideFolder = useCallback(
    (path: string, hide: boolean) => {
      if (!activeDatabase || !hiddenDirs) return;
      const next = hide ? [...hiddenDirs, path] : hiddenDirs.filter((h) => h !== path);
      catalogsApi
        .update(activeDatabase, { hidden_dirs: next })
        .then(setCatalogs)
        .catch((e: Error) => setError(e.message));
    },
    [activeDatabase, hiddenDirs, setCatalogs],
  );

  // folders whose images the duplicate scan does not compare with each other (spec: varianten)
  const variantDirs = catalogs?.active.variant_dirs;
  const setVariantFolder = useCallback(
    (path: string, on: boolean) => {
      if (!activeDatabase || !variantDirs) return;
      const next = on ? [...variantDirs, path] : variantDirs.filter((v) => v !== path);
      catalogsApi
        .update(activeDatabase, { variant_dirs: next })
        .then(setCatalogs)
        .catch((e: Error) => setError(e.message));
    },
    [activeDatabase, variantDirs, setCatalogs],
  );

  const onPromptsImported = useCallback(() => {
    reloadImages();
    setPromptKey((k) => k + 1);
  }, [reloadImages]);

  const onMaintenanceChanged = useCallback(() => {
    reloadMeta();
    reloadImages();
  }, [reloadMeta, reloadImages]);

  const updatePromptQuery = useCallback((patch: Partial<PromptQuery>) => {
    setPromptQuery((current) => {
      const next = { ...current, ...patch };
      save("yamm.thumbnails.prompts", next);
      return next;
    });
  }, []);

  const updateSeriesQuery = useCallback((patch: Partial<SeriesQuery>) => {
    setSeriesQuery((current) => {
      const next = { ...current, ...patch };
      save("yamm.thumbnails.series", next);
      return next;
    });
  }, []);

  /** Show the images of a series in the catalog. */
  function openSeriesImages(series: { id: number; name: string }) {
    catalog.openSeries(series);
    setBackTo("series");
    changeMode("catalog");
  }

  function closeSeries() {
    catalog.closeSeries();
    if (backTo === "series") {
      setBackTo(null);
      changeMode("series");
    }
  }

  // the "✕" of a filter chip: a series or topic entered from its overview leads back there
  function changeFilters(patch: Partial<Filters>) {
    if (patch.series === null && filters.series) closeSeries();
    else if (patch.album === null && filters.album && Object.keys(patch).length === 1) catalog.closeAlbum();
    else if (patch.variantGroup === null && filters.variantGroup && Object.keys(patch).length === 1) catalog.closeVariantGroup();
    else if (patch.similarTo === null && filters.similarTo && Object.keys(patch).length === 1) catalog.closeSimilar();
    else if (patch.cluster === null && filters.cluster && backTo === "topics") {
      setBackTo(null);
      updateFilters(patch);
      changeMode("topics");
    } else if ((backTo === "artists" || backTo === "works") && Object.keys(patch).length === 1 && ("artists" in patch || "works" in patch)) {
      // the last artist or work of the overview closed: back to the overview
      updateFilters(patch);
      const next = { ...filters, ...patch };
      if (next.artists.length === 0 && next.works.length === 0) {
        setBackTo(null);
        returningToCards.current = true;
        changeMode(backTo);
      }
    } else updateFilters(patch);
  }

  // another window or the sidebar renamed the opened album: the filter chip follows
  const openAlbum = filters.album && collections.list?.find((c) => c.id === filters.album?.id);
  const albumName = openAlbum?.name;
  useEffect(() => {
    if (filters.album && albumName && albumName !== filters.album.name) {
      updateFilters({ album: { id: filters.album.id, name: albumName } });
    }
  }, [filters.album, albumName, updateFilters]);

  // leaving a series or topic by any other way forgets where it was entered from
  useEffect(() => {
    if (!filters.series) forgetBackTo("series");
  }, [filters.series, forgetBackTo]);
  useEffect(() => {
    if (!filters.cluster) forgetBackTo("topics");
  }, [filters.cluster, forgetBackTo]);
  const namesFiltered = filters.artists.length > 0 || filters.works.length > 0;
  useEffect(() => {
    if (namesFiltered) return;
    forgetBackTo("artists");
    forgetBackTo("works");
    setRevealFolder(null);
  }, [namesFiltered, forgetBackTo]);

  /** Show the images of a topic in the catalog. */
  function openTopicImages(topic: { id: number; name: string }) {
    catalog.openCluster(topic);
    setBackTo("topics");
    changeMode("catalog");
  }

  /** Show images chosen on the map in the catalog. */
  async function showMapImages(ids: number[]) {
    try {
      const { paths } = await gpsApi.paths(ids);
      catalog.showFiles(paths);
      changeMode("catalog");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  /** Open the duplicate scan with this filter (from the catalog). */
  function scanDuplicates(patch: Partial<Filters>) {
    duplicates.fromFilter(patch);
    changeMode("duplicates");
  }

  /** A tab was chosen: the duplicates take over the catalog's current filter. */
  function openMode(next: Mode) {
    if (next === "duplicates" && mode !== "duplicates") duplicates.takeCatalog(filters);
    changeMode(next);
  }

  function showPromptImages(hash: string, label: string, fromPrompts = false) {
    if (fromPrompts) setBackTo("prompts");
    else forgetBackTo("prompts");
    catalog.showPromptImages(hash, label);
  }

  function chooseFolder(path: string) {
    setFolder(path);
    save("yamm.thumbnails.folder", path);
  }

  // right click on a folder of the tree (folder view): open it and its menu
  const [folderMenu, setFolderMenu] = useState<{ path: string; x: number; y: number } | null>(null);

  function openFolder(path: string) {
    chooseFolder(path);
    changeMode("folders");
  }

  // a command for the folder view from the catalog's folder tree (new, rename, move)
  const [folderCommand, setFolderCommand] = useState<{ path: string; command: FolderViewCommand } | null>(null);
  function openFolderWith(path: string, command?: FolderViewCommand) {
    openFolder(path);
    if (command) setFolderCommand({ path, command });
  }
  // run once: coming back to the folder view later does not repeat it
  useEffect(() => {
    if (mode !== "folders") setFolderCommand(null);
  }, [mode]);

  // the catalog view has it above its grid, the folder view in the header
  const tileSlider = (
    <TileSizeSlider
      value={tileSize}
      onChange={(size) => {
        setTileSize(size);
        save("yamm.thumbnails.size", size);
      }}
    />
  );

  const sidebar = (
    <>
      <Suspense fallback={null}>
        {mode === "duplicates" ? (
          <DuplicateSidebar folders={meta.folders} tags={tags} scope={duplicates.scope} onChange={duplicates.change} />
        ) : mode === "prompts" ? (
          <PromptSidebar
            onImported={onPromptsImported}
            semantic={stats?.semantic_search ?? false}
            onShowFilter={(patch) => {
              setBackTo("prompts");
              catalog.showFilter(patch);
            }}
            onShowFiles={(paths) => {
              setBackTo("prompts");
              catalog.showFiles(paths);
            }}
          />
        ) : mode === "series" ? (
          <SeriesSidebar query={seriesQuery} onChange={updateSeriesQuery} total={seriesTotal}
            issues={seriesIssues}
            onDetect={() => setDetectOpen(true)}
          />
        ) : mode === "catalog" || mode === "map" ? (
          <CatalogSidebar
            tags={tags}
            folders={meta.folders}
            selectedTags={filters.tags}
            excludedTags={filters.excludeTags}
            folder={filters.folder}
            reveal={revealFolder}
            onToggleTag={catalog.toggleTag}
            onExcludeTag={catalog.toggleExcludedTag}
            onFolder={(f) => updateFilters({ folder: f })}
            onCreateTag={tagActions.create}
            onRenameTag={tagActions.rename}
            onDeleteTag={(tag) => void tagActions.remove(tag)}
            onTagSynonyms={tagActions.synonyms}
            onMergeTag={tagActions.merge}
            onImported={onImported}
            tagCount={stats?.tags ?? null}
            filters={filters}
            recentFilters={catalog.recent}
            onApplyFilters={(saved) => updateFilters(restore(saved))}
            collections={collections}
            onOpenAlbum={catalog.openAlbum}
            onCloseAlbum={catalog.closeAlbum}
            onFiltersChange={updateFilters}
            onFolderView={openFolderWith}
            onSeriesMade={onImported}
            onFolderDeleted={onFolderDeleted}
            onFolderRemoved={onFolderRemoved}
          />
        ) : mode === "artists" || mode === "works" ? (
          <div ref={setLetterSlot} className="min-h-0 flex-1 overflow-y-auto" />
        ) : mode === "topics" || mode === "names" ? null : (
          <DirectoryPicker
            selected={folder}
            onSelect={chooseFolder}
            reloadKey={treeKey}
            catalog={catalogFolders}
            hidden={hiddenDirs}
            onHide={catalogs?.manageable ? hideFolder : undefined}
            onContextMenu={
              mode === "folders"
                ? (path, event) => {
                    chooseFolder(path);
                    setFolderMenu({ path, x: event.clientX, y: event.clientY });
                  }
                : undefined
            }
          />
        )}
      </Suspense>
    </>
  );

  return (
    <ActiveCatalog.Provider value={catalogs?.active ?? null}>
      <SetVariantFolder.Provider value={catalogs?.manageable ? setVariantFolder : null}>
      {/* images rated in a show of a collection or series: the catalog view reloads */}
      <SlideshowProvider onEdited={reloadImages} onVideo={reloadImages}>
      <SidebarLayout sidebar={sidebar} open={menuOpen} onClose={closeMenu} contentRef={contentRef} collapsed={sidebarHidden}>
        <header className="relative z-30 flex flex-col gap-3 border-b border-neutral-800 bg-neutral-950/90 px-3 py-3 backdrop-blur sm:px-6 sm:py-4 md:sticky md:top-0">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <SidebarToggle
              open={menuOpen}
              onToggle={() => setMenuOpen(!menuOpen)}
              collapsed={sidebarHidden}
              onCollapse={toggleSidebar}
            />
            <h1 className="flex items-baseline gap-2 text-xl font-semibold">
              YAMM
              {version && <span className="text-xs font-normal text-neutral-500">{version}</span>}
              <AboutButton />
            </h1>
            {catalogs && <CatalogSwitcher state={catalogs} onState={setCatalogs} />}
            <ModeTabs mode={mode} onChange={openMode} topics={stats?.semantic_search ?? false} prompts={!promptsHidden} names={namesOffered} map={mapOffered} />
            {mode === "catalog" && stats && <CatalogCounts stats={stats} onFilter={updateFilters} onRemoved={onMaintenanceChanged} />}
            <div className="ml-auto flex items-center gap-2 sm:gap-3">
              {mode === "folders" && tileSlider}
              <JobsButton />
              <UpscaleQueue refreshKey={upscaleKey} onOpenFolder={openFolder} onItemsDone={onUpscaleItemsDone} />
              <AdminMenu
                maintenanceKey={maintenanceKey}
                onMaintenanceChanged={onMaintenanceChanged}
                importer={<DarktableImport library={stats?.darktable_library ?? null} onImported={onImported} />}
                view={
                  mode === "catalog"
                    ? (close) => (
                        <>
                          <FilterActions
                            series={filters.series !== null}
                            onScanDuplicates={() => {
                              close();
                              scanDuplicates(filters);
                            }}
                            onDetectSeries={() => {
                              close();
                              setDetectOpen(true);
                            }}
                          />
                          <ExportMenu
                            menu
                            target={{ filter: filters }}
                            scope="alle Bilder des aktuellen Filters"
                            onChosen={close}
                          />
                          <button
                            type="button"
                            role="menuitem"
                            onClick={() => {
                              close();
                              setZipFilter(filters);
                            }}
                            title="Alle Bilder des Filters mit XMP-Dateien, Prompt-JSON, Tags und Bewertung in ein Zip packen, um sie in einer anderen YAMM-Installation einzuspielen"
                            className="flex w-full flex-col items-start gap-0.5 rounded-md px-3 py-2 text-left hover:bg-neutral-800"
                          >
                            <span className="text-sm text-neutral-100">📦 Als Zip mit Dateien …</span>
                          </button>
                          {stats?.semantic_search && <TasteButton onShowFiles={catalog.showFiles} onOpened={close} />}
                        </>
                      )
                    : undefined
                }
              />
            </div>
          </div>
          {mode === "catalog" && stats && <UnreachableNotice stats={stats} />}
          {mode === "catalog" && (
            <FilterBar
              filters={filters}
              cameras={meta.cameras}
              contentSearch={stats?.semantic_search ?? false}
              onChange={changeFilters}
              onReset={() => updateFilters(DEFAULT_FILTERS)}
              viewControls={false}
              sortButtons
            />
          )}
          {mode === "duplicates" && (
            <FilterBar
              filters={duplicates.scope.filters}
              cameras={meta.cameras}
              onChange={(patch) =>
                duplicates.change({ ...duplicates.scope, filters: { ...duplicates.scope.filters, ...patch } })
              }
              defaults={DEFAULT_SCOPE.filters}
              onReset={() => duplicates.change(DEFAULT_SCOPE)}
              stackTitle={
                "An: von jeder Serie nur ein Bild (das Titelbild) vergleichen – fast gleiche Serienbilder gelten nicht als " +
                "Duplikate · Aus: alle Bilder einzeln vergleichen"
              }
            />
          )}
          {error && <p className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>}
        </header>

        <main className="px-3 py-4 sm:px-6 sm:py-5">
          <Suspense fallback={<p className="text-sm text-neutral-500">Lädt …</p>}>
            {mode === "catalog" && backTo === "prompts" && promptsOffered && filters.promptHash && (
              <button
                type="button"
                onClick={() => {
                  setBackTo(null);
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
                onFiltersChange={changeFilters}
                catalogTotal={stats?.images ?? null}
                tileSlider={tileSlider}
                tileSize={tileSize}
                reloadKey={reloadKey}
                tags={tags}
                onTag={(path, exclude) => {
                  if (exclude) {
                    if (!filters.excludeTags.includes(path)) catalog.toggleExcludedTag(path);
                  } else if (!filters.tags.includes(path)) catalog.toggleTag(path);
                }}
                onTagsChanged={meta.setTags}
                upscaleOptions={upscaleOptions}
                onUpscaleStarted={() => setUpscaleKey((k) => k + 1)}
                upscaleDoneKey={upscaleDoneKey}
                onShowPromptImages={showPromptImages}
                onSimilar={catalog.showSimilar}
                onSimilarContent={stats?.semantic_search ? catalog.showSimilarContent : undefined}
                onScanDuplicates={(f) => scanDuplicates({ folder: f })}
                onCatalogChanged={reloadMeta}
                onOpenSeries={(series) => {
                  forgetBackTo("series");
                  catalog.openSeries(series);
                }}
                onOpenVariants={catalog.openVariantGroup}
                onCloseSeries={closeSeries}
                collections={collections}
                onCloseAlbum={catalog.closeAlbum}
                onShowFilters={updateFilters}
                onSeriesMade={onImported}
                onFolderDeleted={onFolderDeleted}
                onFolderRemoved={onFolderRemoved}
              />
            ) : mode === "duplicates" ? (
              <DuplicateView
                scope={duplicates.scope}
                onShowGroup={catalog.showFiles}
                onSimilar={catalog.showSimilarFile}
                onCatalogChanged={onMaintenanceChanged}
              />
            ) : mode === "series" ? (
              <SeriesView
                query={seriesQuery}
                reloadKey={seriesKey}
                onTotal={setSeriesTotal}
                onIssues={setSeriesIssues}
                onOpen={openSeriesImages}
                onChanged={onMaintenanceChanged}
              />
            ) : mode === "topics" ? (
              <TopicsView filters={filters} onOpen={openTopicImages} onTagged={meta.reload} />
            ) : mode === "map" ? (
              <MapView filters={filters} onShow={(ids) => void showMapImages(ids)} />
            ) : mode === "artists" || mode === "works" ? (
              <ArtistsView
                key={mode}
                view={mode}
                reloadKey={reloadKey}
                onOpen={(paths, folder) => {
                  updateFilters({ ...DEFAULT_FILTERS, ...ANY_RATING, [mode === "artists" ? "artists" : "works"]: paths });
                  setBackTo(mode);
                  setRevealFolder(folder ?? null);
                  changeMode("catalog");
                }}
                onShown={() => {
                  if (!returningToCards.current) return;
                  returningToCards.current = false;
                  view.restoreScroll(mode);
                }}
                letterSlot={sidebarHidden ? null : letterSlot}
                onShowNames={(query) => {
                  setNamesQuery(query);
                  changeMode("names");
                }}
                onShowFolder={openFolder}
              />
            ) : mode === "names" ? (
              <NamesView
                initialQuery={namesQuery}
                onTagged={() => {
                  meta.reload();
                  reloadImages();
                }}
                onShowTag={(tag) => {
                  updateFilters({ ...DEFAULT_FILTERS, ...ANY_RATING, tags: [tag] });
                  changeMode("catalog");
                }}
              />
            ) : mode === "prompts" ? null : (
              <FolderView
                folder={folder}
                inCatalog={folder ? (catalogFolders.get(folder) ?? 0) : 0}
                tileSize={tileSize}
                onImported={onImported}
                onChanged={onFilesChanged}
                onSeriesMade={onImported}
                onFolderDeleted={onFolderDeleted}
                onFolderRemoved={onFolderRemoved}
                onUnhide={catalogs?.manageable ? (path) => hideFolder(path, false) : undefined}
                menuRequest={folderMenu}
                commandRequest={folderCommand}
              />
            )}
            {view.promptsOpened && (
              <div hidden={mode !== "prompts"}>
                <PromptView
                  query={promptQuery}
                  onQuery={updatePromptQuery}
                  reloadKey={promptKey}
                  onShowImages={(hash, label) => showPromptImages(hash, label, true)}
                  onShowFiles={(paths) => {
                    setBackTo("prompts");
                    catalog.showFiles(paths);
                  }}
                  variants={stats?.semantic_search ?? false}
                />
              </div>
            )}
          </Suspense>
        </main>
      </SidebarLayout>
      </SlideshowProvider>
      {detectOpen && (
        <Suspense fallback={null}>
          <SeriesDetectDialog
            filters={mode === "series" ? { ...DEFAULT_FILTERS, ...ANY_RATING } : filters}
            onClose={() => setDetectOpen(false)}
            onApplied={() => {
              reloadImages();
              setSeriesKey((k) => k + 1);
            }}
          />
        </Suspense>
      )}
      {zipFilter && (
        <Suspense fallback={null}>
          <ZipExportDialog target={{ filter: zipFilter }} onClose={() => setZipFilter(null)} />
        </Suspense>
      )}
      <DialogHost />
      </SetVariantFolder.Provider>
    </ActiveCatalog.Provider>
  );
}
