import { useCallback, useEffect, useMemo, useState } from "react";
import { DirectoryPicker, fileItems, formatBytes, Lightbox, SidebarLayout, type FileInfo } from "@yamm/ui";
import { api, catalogUrl, scopeFromUrl, type ScanSource } from "./api";
import { CatalogPicker } from "./components/CatalogPicker";
import { ImageTile } from "./components/ImageTile";
import { JobBanner } from "./components/JobBanner";
import { ScanForm } from "./components/ScanForm";
import { SimilarPanel } from "./components/SimilarPanel";
import type { AppLink, CatalogScope, Job, ScanResult, Stats } from "./types";

const POLL_MS = 1500;
const FOLDER_KEY = "yamm.duplicates.folder";
const MODE_KEY = "yamm.duplicates.mode";
const SCOPE_KEY = "yamm.duplicates.catalog";
const EMPTY_SCOPE: CatalogScope = { folder: null, tags: [], match_all: true };

type Mode = "folders" | "catalog";

function load(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function store(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // storage unavailable (private mode): selection just isn't remembered
  }
}

function loadScope(): CatalogScope {
  try {
    return { ...EMPTY_SCOPE, ...JSON.parse(load(SCOPE_KEY) ?? "{}") };
  } catch {
    return EMPTY_SCOPE;
  }
}

function describeScope(scope: CatalogScope): string {
  const folder = scope.folder ?? "alle Ordner";
  const tags = scope.tags.length ? ` · Tags: ${scope.tags.join(scope.match_all ? " + " : " | ")}` : "";
  return `Katalog: ${folder}${tags}`;
}

const tabClass = (active: boolean) =>
  `flex-1 py-2.5 text-sm font-medium ${active ? "border-b-2 border-sky-500 text-white" : "text-neutral-400 hover:text-neutral-200"}`;

// a link from the thumbnail viewer presets the catalog tab (read once, then removed)
const linkedScope = scopeFromUrl(window.location.search);
if (linkedScope) window.history.replaceState(null, "", window.location.pathname);

export default function App() {
  const [folder, setFolder] = useState<string | null>(() => load(FOLDER_KEY));
  const [mode, setMode] = useState<Mode>(() =>
    linkedScope || load(MODE_KEY) === "catalog" ? "catalog" : "folders",
  );
  const [scope, setScope] = useState<CatalogScope>(() => linkedScope ?? loadScope());
  const [thumbnailViewer, setThumbnailViewer] = useState<AppLink | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [result, setResult] = useState<ScanResult | null>(null);
  const [minSimilarity, setMinSimilarity] = useState(0.95);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [lightbox, setLightbox] = useState<{ files: FileInfo[]; index: number } | null>(null);
  const [similarTo, setSimilarTo] = useState<FileInfo | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refreshStats = useCallback(() => {
    api.stats().then(setStats).catch((e: Error) => setError(e.message));
  }, []);

  // Restore the latest job (and its result) after a page reload.
  useEffect(() => {
    refreshStats();
    api
      .links()
      .then((links) => setThumbnailViewer(links.thumbnail_viewer))
      .catch(() => undefined);
    api
      .jobs()
      .then((jobs) => {
        const latest = jobs.find((j) => j.kind === "scan");
        if (!latest) return;
        setJob(latest);
        if (latest.result) setResult(latest.result);
      })
      .catch((e: Error) => setError(e.message));
  }, [refreshStats]);

  // Poll the active job until it finishes.
  useEffect(() => {
    if (!job || job.status === "done" || job.status === "failed") return;
    const timer = setTimeout(() => {
      api
        .job(job.id)
        .then((next) => {
          setJob(next);
          if (next.status === "done" && next.result) {
            setResult(next.result);
            setSelected(new Set());
            refreshStats();
          }
        })
        .catch((e: Error) => setError(e.message));
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job, refreshStats]);

  const busy = job?.status === "queued" || job?.status === "running";
  const allFiles = useMemo(() => result?.groups.flat() ?? [], [result]);
  const selectedBytes = useMemo(
    () => allFiles.filter((f) => selected.has(f.path)).reduce((sum, f) => sum + f.size, 0),
    [allFiles, selected],
  );

  function selectFolder(path: string) {
    setFolder(path);
    store(FOLDER_KEY, path);
  }

  function changeMode(next: Mode) {
    setMode(next);
    store(MODE_KEY, next);
  }

  function changeScope(next: CatalogScope) {
    setScope(next);
    store(SCOPE_KEY, JSON.stringify(next));
  }

  const source: ScanSource | null = mode === "catalog" ? { catalog: scope } : folder ? { folder } : null;
  const sourceLabel = mode === "catalog" ? describeScope(scope) : folder;

  function startScan(recursive: boolean, similarity: number) {
    if (!source) return;
    setError(null);
    setMessage(null);
    setMinSimilarity(similarity);
    api
      .scan(source, recursive, similarity)
      .then(setJob)
      .catch((e: Error) => setError(e.message));
  }

  function toggle(path: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  }

  function selectAllButBest() {
    setSelected(new Set(result?.groups.flatMap((group) => group.slice(1).map((f) => f.path))));
  }

  async function trashSelected() {
    const paths = [...selected];
    if (!paths.length) return;
    const ok = window.confirm(
      `${paths.length} Datei(en) (${formatBytes(selectedBytes)}) in den Papierkorb-Ordner verschieben?`,
    );
    if (!ok) return;
    try {
      const res = await api.trash(paths);
      const moved = new Set(Object.keys(res.moved));
      setResult((current) =>
        current && {
          ...current,
          groups: current.groups
            .map((group) => group.filter((f) => !moved.has(f.path)))
            .filter((group) => group.length > 1),
        },
      );
      setSelected(new Set(paths.filter((p) => !moved.has(p))));
      const failed = Object.entries(res.failed);
      setMessage(`${moved.size} Datei(en) verschoben.`);
      setError(failed.length ? `Fehlgeschlagen: ${failed.map(([p, e]) => `${p}: ${e}`).join("; ")}` : null);
      refreshStats();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <SidebarLayout
      sidebar={
        <>
          <div className="flex border-b border-neutral-800" role="tablist">
            <button type="button" role="tab" aria-selected={mode === "folders"} className={tabClass(mode === "folders")} onClick={() => changeMode("folders")}>
              Ordner
            </button>
            <button type="button" role="tab" aria-selected={mode === "catalog"} className={tabClass(mode === "catalog")} onClick={() => changeMode("catalog")}>
              Katalog
            </button>
          </div>
          {mode === "folders" ? (
            <DirectoryPicker selected={folder} onSelect={selectFolder} />
          ) : (
            <CatalogPicker scope={scope} onChange={changeScope} />
          )}
        </>
      }
    >
      <header className="sticky top-0 z-30 border-b border-neutral-800 bg-neutral-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-screen-2xl flex-col gap-3 px-6 py-4">
          <div className="flex items-baseline gap-4">
            <h1 className="text-xl font-semibold">YAMM Duplicate Viewer</h1>
            {stats && (
              <span className="text-sm text-neutral-400">
                {stats.embeddings.toLocaleString("de-DE")} Bilder indiziert
              </span>
            )}
          </div>
          <ScanForm source={sourceLabel} busy={busy} onScan={startScan} />
          {job && <JobBanner job={job} />}
          {error && (
            <div className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">
              {error}
            </div>
          )}
          {result && (
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <span className="text-neutral-300">
                <strong>{result.groups.length}</strong> Gruppen · {allFiles.length} Dateien ·{" "}
                {result.image_count} Bilder gescannt
                {result.encoded !== null && ` (${result.encoded} neu analysiert)`} in{" "}
                <span className="font-mono">{result.folder}</span>
              </span>
              {message && <span className="text-emerald-400">{message}</span>}
              <div className="ml-auto flex gap-2">
                <button
                  type="button"
                  onClick={selectAllButBest}
                  disabled={!result.groups.length}
                  className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800 disabled:opacity-40"
                >
                  Alle außer bester markieren
                </button>
                <button
                  type="button"
                  onClick={() => setSelected(new Set())}
                  disabled={!selected.size}
                  className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800 disabled:opacity-40"
                >
                  Auswahl aufheben
                </button>
                <button
                  type="button"
                  onClick={trashSelected}
                  disabled={!selected.size}
                  className="rounded-lg bg-red-600 px-3 py-1.5 font-medium text-white hover:bg-red-500 disabled:bg-neutral-800 disabled:text-neutral-500"
                >
                  {selected.size} in Papierkorb ({formatBytes(selectedBytes)})
                </button>
              </div>
            </div>
          )}
        </div>
      </header>

      <main className="mx-auto flex max-w-screen-2xl flex-col gap-4 px-6 py-6">
        {result && result.groups.length === 0 && (
          <p className="py-16 text-center text-neutral-400">Keine Duplikate gefunden. 🎉</p>
        )}
        {!result && !busy && (
          <p className="py-16 text-center text-neutral-500">
            Links einen Ordner oder im Tab „Katalog“ Darktable-Ordner und Tags wählen und scannen – Bilder werden mit ResNet-50 analysiert, bereits gespeicherte Analysen werden wiederverwendet.
          </p>
        )}
        {result?.groups.map((group, g) => (
          <section key={group[0].path} className="rounded-xl border border-neutral-800 bg-neutral-900/60 p-4">
            <h2 className="mb-3 flex items-center gap-3 text-sm text-neutral-400">
              Gruppe {g + 1} · {group.length} Bilder
              {thumbnailViewer && (
                <a
                  href={catalogUrl(thumbnailViewer, group.map((f) => f.path))}
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs text-sky-400 hover:text-sky-300"
                  title="Im Thumbnail Viewer bewerten, taggen oder ablehnen"
                >
                  Im Katalog zeigen ↗
                </a>
              )}
            </h2>
            <div className="flex flex-wrap gap-3">
              {group.map((file, i) => (
                <ImageTile
                  key={file.path}
                  file={file}
                  keep={i === 0}
                  selected={selected.has(file.path)}
                  onToggle={() => toggle(file.path)}
                  onOpen={() => setLightbox({ files: group, index: i })}
                  onSimilar={() => setSimilarTo(file)}
                />
              ))}
            </div>
          </section>
        ))}
      </main>

      {similarTo && (
        <SimilarPanel
          file={similarTo}
          maxDistance={Number((1 - minSimilarity).toFixed(3))}
          onOpen={(files, index) => setLightbox({ files, index })}
          onClose={() => setSimilarTo(null)}
        />
      )}
      {lightbox && (
        <Lightbox
          items={fileItems(lightbox.files)}
          index={lightbox.index}
          onIndex={(index) => setLightbox((lb) => lb && { ...lb, index })}
          onClose={() => setLightbox(null)}
        />
      )}
    </SidebarLayout>
  );
}
