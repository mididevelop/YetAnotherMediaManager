import { useCallback, useEffect, useMemo, useState } from "react";
import { DirectoryPicker, fileItems, formatBytes, Lightbox, SidebarLayout, type FileInfo } from "@yamm/ui";
import { api } from "./api";
import { ImageTile } from "./components/ImageTile";
import { JobBanner } from "./components/JobBanner";
import { ScanForm } from "./components/ScanForm";
import { SimilarPanel } from "./components/SimilarPanel";
import type { Job, ScanResult, Stats } from "./types";

const POLL_MS = 1500;
const FOLDER_KEY = "yamm.duplicates.folder";

function loadFolder(): string | null {
  try {
    return localStorage.getItem(FOLDER_KEY);
  } catch {
    return null;
  }
}

function saveFolder(path: string) {
  try {
    localStorage.setItem(FOLDER_KEY, path);
  } catch {
    // storage unavailable (private mode): selection just isn't remembered
  }
}

export default function App() {
  const [folder, setFolder] = useState<string | null>(loadFolder);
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
    saveFolder(path);
  }

  function startScan(folder: string, recursive: boolean, similarity: number) {
    setError(null);
    setMessage(null);
    setMinSimilarity(similarity);
    api
      .scan(folder, recursive, similarity)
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
    <SidebarLayout sidebar={<DirectoryPicker selected={folder} onSelect={selectFolder} />}>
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
          <ScanForm folder={folder} busy={busy} onScan={startScan} />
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
                {result.image_count} Bilder gescannt in <span className="font-mono">{result.folder}</span>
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
            Links einen Ordner wählen und scannen – Bilder werden mit ResNet-50 analysiert und in der Datenbank gespeichert.
          </p>
        )}
        {result?.groups.map((group, g) => (
          <section key={group[0].path} className="rounded-xl border border-neutral-800 bg-neutral-900/60 p-4">
            <h2 className="mb-3 text-sm text-neutral-400">
              Gruppe {g + 1} · {group.length} Bilder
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
