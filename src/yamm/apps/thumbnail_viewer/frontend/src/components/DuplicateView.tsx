import { formatBytes, formatCount, formatDimensions, isPdfName, isVideoName, Lightbox, parentDir, type LightboxItem } from "@yamm/ui";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { catalogApi, catalogDisplayUrl, catalogThumbnailUrl, duplicatesApi } from "../api";
import { PROTECTED_HINT, useProtectedFiles } from "../catalog";
import { confirmDelete, describeFiles } from "../deletion";
import { confirmDialog } from "./Dialogs";
import { describe } from "../filters";
import { loadValue, save } from "../storage";
import {
  ANY_RATING,
  DEFAULT_FILTERS,
  type CatalogImage,
  type DuplicateFile,
  type DuplicateJob,
  type DuplicateScope,
  type DuplicateStats,
  type ImageEdit,
  type ScanMatch,
  type ScanResult,
} from "../types";
import { isActive, JobBanner, usePolling } from "./JobBanner";
import { lazyNamed } from "../lazyNamed";

// loaded on first use (keeps the main bundle small)
const CompareView = lazyNamed(() => import("./CompareView"), "CompareView");

/** The compare view shows at most this many images side by side. */
const COMPARE_MAX = 4;

const SIMILARITY_KEY = "yamm.thumbnails.duplicateSimilarity";
const MATCH_KEY = "yamm.thumbnails.duplicateMatch";

const MATCHES: [ScanMatch, string][] = [
  ["content", "Bildinhalt"],
  ["name", "Dateiname"],
  ["stem", "Dateiname ohne Endung"],
];

interface Props {
  scope: DuplicateScope;
  /** Show the files of one group in the catalog (to rate, tag or reject them there). */
  onShowGroup: (paths: string[]) => void;
  /** Show the catalog images visually similar to a file. */
  onSimilar: (file: DuplicateFile) => void;
  /** Images were deleted: folder/tag counts and stats changed. */
  onCatalogChanged: () => void;
}

/** Short description of a scope, e.g. "📁 pics · Beach + Sea · ★≥3". */
export function describeScope(scope: DuplicateScope): string {
  const folders = scope.folders.map((f) => `📁 ${f.split("/").filter(Boolean).slice(-1)[0]}`);
  const { series, album } = scope.filters;
  const groups = [...(series ? [`🎞 ${series.name}`] : []), ...(album ? [`🖼 ${album.name}`] : [])];
  const rest = describe({ ...scope.filters, folder: null });
  const text = [...folders, ...groups, ...(rest === "Alle Bilder" ? [] : [rest])].join(" · ") || "Alle Bilder";
  return scope.folders.length && !scope.recursive ? `${text} (ohne Unterordner)` : text;
}


/** The result of a finished scan (an analysis has no groups). */
const scanResult = (job: DuplicateJob): ScanResult | null =>
  job.kind === "duplicate_scan" && job.result && "groups" in job.result ? job.result : null;

interface TileProps {
  file: DuplicateFile;
  keep: boolean;
  selected: boolean;
  onToggle: () => void;
  onOpen: () => void;
  onSimilar: () => void;
}

function DuplicateTile({ file, keep, selected, onToggle, onOpen, onSimilar }: TileProps) {
  return (
    <figure
      className={`relative flex w-56 flex-col overflow-hidden rounded-lg border bg-neutral-950 transition ${
        selected ? "border-red-500 ring-2 ring-red-500/40" : "border-neutral-800 hover:border-neutral-600"
      }`}
    >
      <button
        type="button"
        onClick={onOpen}
        className="flex h-44 items-center justify-center bg-[repeating-conic-gradient(#1c1c1c_0_25%,#141414_0_50%)] bg-[length:16px_16px]"
        title="Vergrößern"
      >
        <img
          src={catalogThumbnailUrl(file.image_id)}
          alt={file.name}
          loading="lazy"
          className={`max-h-44 max-w-full object-contain ${selected ? "opacity-50" : ""}`}
        />
      </button>
      <label className="absolute top-2 left-2 flex cursor-pointer items-center rounded-md bg-black/70 p-1.5">
        <input
          type="checkbox"
          checked={selected}
          onChange={onToggle}
          className="size-4 accent-red-500"
          aria-label={`${file.name} zum Löschen markieren`}
        />
      </label>
      {keep && (
        <span className="absolute top-2 right-2 rounded-md bg-emerald-600/90 px-2 py-0.5 text-xs font-medium text-white">
          Beste Qualität
        </span>
      )}
      <figcaption className="flex flex-col gap-0.5 p-2 text-xs">
        <span className="truncate font-medium text-neutral-100" title={file.name}>
          {file.name}
        </span>
        <span className="truncate font-mono text-neutral-500" title={file.path}>
          {parentDir(file.path)}
        </span>
        <span className="flex justify-between text-neutral-400">
          <span>{formatDimensions(file.width, file.height)}</span>
          <span>{formatBytes(file.size)}</span>
        </span>
        <button type="button" onClick={onSimilar} className="mt-1 self-start text-sky-400 hover:text-sky-300">
          ≈ Ähnliche im Katalog
        </button>
      </figcaption>
    </figure>
  );
}

/**
 * Duplicate finder: scans the chosen catalog images (CNN embeddings, stored ones are
 * reused), shows the groups best-to-keep first and deletes the marked copies through the
 * catalog (files with their sidecars into the trash folder).
 */
export function DuplicateView({ scope, onShowGroup, onSimilar, onCatalogChanged }: Props) {
  const protectedFiles = useProtectedFiles();
  const [similarity, setSimilarity] = useState(() => loadValue(SIMILARITY_KEY, 0.95));
  const [match, setMatch] = useState<ScanMatch>(() => loadValue<ScanMatch>(MATCH_KEY, "content"));
  const [stats, setStats] = useState<DuplicateStats | null>(null);
  // the latest scan and the latest analysis (new catalog images, queued after imports)
  const [job, setJob] = useState<DuplicateJob | null>(null);
  const [analysis, setAnalysis] = useState<DuplicateJob | null>(null);
  const [result, setResult] = useState<ScanResult | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [lightbox, setLightbox] = useState<{ files: DuplicateFile[]; index: number } | null>(null);
  // catalog images shown side by side (rated, labelled or rejected right there)
  const [compare, setCompare] = useState<CatalogImage[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // a scan was started here: the restored latest scan must not replace it
  const scanStarted = useRef(false);

  const refreshStats = useCallback(() => {
    duplicatesApi
      .stats()
      .then(setStats)
      .catch((e: Error) => setError(e.message));
  }, []);
  const showError = useCallback((e: Error) => setError(e.message), []);

  // restore the latest scan (and its result) after a reload or a tab change
  useEffect(() => {
    refreshStats();
    duplicatesApi
      .jobs()
      .then((jobs) => {
        const scan = jobs.find((j) => j.kind === "duplicate_scan");
        if (scan && !scanStarted.current) {
          setJob(scan);
          setResult(scanResult(scan));
        }
        // a finished analysis needs no banner: the counts above tell the outcome
        const latestAnalysis = jobs.find((j) => j.kind === "duplicate_analysis");
        if (latestAnalysis && isActive(latestAnalysis)) setAnalysis(latestAnalysis);
      })
      .catch(showError);
  }, [refreshStats, showError]);

  // poll the active scan and analysis until they finish
  const scanUpdated = useCallback(
    (next: DuplicateJob) => {
      setJob(next);
      if (next.status !== "queued" && next.status !== "running") setMessage(null);
      if (next.status === "cancelled") refreshStats();
      const done = next.status === "done" ? scanResult(next) : null;
      if (done) {
        setResult(done);
        setSelected(new Set());
        refreshStats();
      }
    },
    [refreshStats],
  );
  const analysisUpdated = useCallback(
    (next: DuplicateJob) => {
      setAnalysis(next.status === "done" ? null : next);
      if (!isActive(next)) refreshStats();
    },
    [refreshStats],
  );
  usePolling(job, duplicatesApi.job, scanUpdated, showError);
  usePolling(analysis, duplicatesApi.job, analysisUpdated, showError);

  const busy = isActive(job);
  const byName = result?.match === "name" || result?.match === "stem";
  const analysing = isActive(analysis);
  const allFiles = useMemo(() => result?.groups.flat() ?? [], [result]);
  const selectedBytes = useMemo(
    () => allFiles.filter((f) => selected.has(f.image_id)).reduce((sum, f) => sum + f.size, 0),
    [allFiles, selected],
  );
  const items: LightboxItem[] = useMemo(
    () =>
      (lightbox?.files ?? []).map((f) => ({
        key: f.path,
        src: catalogDisplayUrl(f.image_id),
        video: isVideoName(f.path),
        pdf: isPdfName(f.path),
        poster: isVideoName(f.path) ? catalogThumbnailUrl(f.image_id, 512) : undefined,
        title: f.path,
        details: `${formatDimensions(f.width, f.height)} · ${formatBytes(f.size)}`,
      })),
    [lightbox],
  );

  async function startScan() {
    const whole = describeScope(scope) === "Alle Bilder";
    if (
      whole &&
      match === "content" &&
      !(await confirmDialog(
        `Den ganzen Katalog scannen?${stats ? ` Es sind ${formatCount(stats.embeddings)} Bilder bereits analysiert, alle anderen werden neu analysiert.` : ""} Das kann sehr lange dauern.`,
        { confirmLabel: "Ganzen Katalog scannen" },
      ))
    )
      return;
    scanStarted.current = true;
    setError(null);
    setMessage(null);
    duplicatesApi
      .scan(scope, similarity, match)
      .then(setJob)
      .catch((e: Error) => setError(e.message));
  }

  function cancelScan() {
    if (!job) return;
    setMessage("Abbruch angefordert – der Scan stoppt beim nächsten Schritt …");
    duplicatesApi
      .cancel(job.id)
      .then(setJob)
      .catch((e: Error) => setError(e.message));
  }

  function startAnalysis() {
    setError(null);
    duplicatesApi
      .analyse()
      .then(setAnalysis)
      .catch((e: Error) => setError(e.message));
  }

  function cancelAnalysis() {
    if (!analysis) return;
    setMessage("Abbruch angefordert – die Analyse stoppt beim nächsten Schritt …");
    duplicatesApi
      .cancel(analysis.id)
      .then(setAnalysis)
      .catch((e: Error) => setError(e.message));
  }

  /** Open the compare view for up to four files (their catalog images, best first). */
  async function openCompare(files: DuplicateFile[]) {
    const chosen = files.slice(0, COMPARE_MAX);
    setError(null);
    try {
      const filters = { ...DEFAULT_FILTERS, ...ANY_RATING, rejected: true, missing: "show" as const, paths: chosen.map((f) => f.path) };
      const page = await catalogApi.images(filters, 0, 100);
      const byId = new Map(page.images.map((img) => [img.id, img]));
      const images = chosen.map((f) => byId.get(f.image_id)).filter((img) => img !== undefined);
      if (images.length < 2) throw new Error("Die Bilder sind nicht mehr im Katalog.");
      setCompare(images);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  /** Rating, labels or reject changed in the compare view. */
  async function editCompared(ids: number[], change: ImageEdit) {
    try {
      const changed = await catalogApi.editImages(ids, change);
      setCompare((current) => current && current.map((img) => (changed[img.id] ? { ...img, ...changed[img.id] } : img)));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function toggle(id: number) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  /** Make the files variants of each other: groups made only of them leave the result. */
  async function markVariants(files: DuplicateFile[]) {
    const ids = [...new Set(files.map((f) => f.image_id))];
    if (ids.length < 2) return;
    setError(null);
    try {
      await duplicatesApi.markVariants(ids);
      const marked = new Set(ids);
      setResult(
        (current) =>
          current && { ...current, groups: current.groups.filter((group) => !group.every((f) => marked.has(f.image_id))) },
      );
      setSelected((current) => new Set([...current].filter((id) => !marked.has(id))));
      setMessage(`${ids.length} Bilder als Varianten markiert – der nächste Scan meldet sie nicht mehr untereinander.`);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function deleteSelected() {
    const ids = [...selected];
    if (!ids.length) return;
    try {
      const choice = await confirmDelete(ids);
      if (!choice) return;
      const res = await catalogApi.deleteImages(ids, choice.withOriginals);
      const failed = new Set(Object.keys(res.failed));
      const gone = new Set(allFiles.filter((f) => selected.has(f.image_id) && !failed.has(f.path)).map((f) => f.image_id));
      setResult(
        (current) =>
          current && {
            ...current,
            groups: current.groups
              .map((group) => group.filter((f) => !gone.has(f.image_id)))
              .filter((group) => group.length > 1),
          },
      );
      setSelected(new Set(ids.filter((id) => !gone.has(id))));
      setMessage(`Gelöscht – nach ${res.trash_dir} verschoben: ${describeFiles(Object.keys(res.moved))}.`);
      setError(failed.size ? `Fehlgeschlagen: ${Object.entries(res.failed).map(([p, e]) => `${p}: ${e}`).join("; ")}` : null);
      refreshStats();
      onCatalogChanged();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          startScan();
        }}
        className="flex flex-wrap items-end gap-4 rounded-xl border border-neutral-800 bg-neutral-900 p-4"
      >
        <div className="flex min-w-72 flex-1 flex-col gap-1 text-sm">
          <span className="text-neutral-400">
            Auswahl (links und Filterleiste){stats && ` · ${formatCount(stats.embeddings)} Bilder bereits analysiert`}
          </span>
          <span
            className="truncate rounded-lg border border-neutral-700 bg-neutral-950 px-3 py-2 font-mono"
            title={describeScope(scope)}
            aria-label="Gewählte Bilder"
          >
            {describeScope(scope)}
          </span>
        </div>
        <label className="flex flex-col gap-1 text-sm">
          <span className="text-neutral-400">Vergleichen nach</span>
          <select
            value={match}
            onChange={(e) => {
              setMatch(e.target.value as ScanMatch);
              save(MATCH_KEY, e.target.value);
            }}
            className="rounded-lg border border-neutral-700 bg-neutral-950 px-2 py-2"
            title="Bildinhalt: ähnlich aussehende Bilder (ResNet-50) · Dateiname: gleich benannte Dateien in verschiedenen Ordnern"
          >
            {MATCHES.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className={`w-56 flex-col gap-1 text-sm ${match === "content" ? "flex" : "hidden"}`}>
          <span className="flex justify-between text-neutral-400">
            Ähnlichkeit <span className="font-mono text-neutral-200">{(similarity * 100).toFixed(1)} %</span>
          </span>
          <input
            type="range"
            min={0.85}
            max={0.995}
            step={0.005}
            value={similarity}
            onChange={(e) => {
              setSimilarity(Number(e.target.value));
              save(SIMILARITY_KEY, Number(e.target.value));
            }}
            className="accent-sky-500"
          />
        </label>
        <button
          type="submit"
          disabled={busy}
          className="rounded-lg bg-sky-600 px-5 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:bg-neutral-700 disabled:text-neutral-400"
        >
          {busy ? "Scan läuft …" : "Scannen"}
        </button>
        {stats?.available && stats.unanalysed > 0 && (
          <button
            type="button"
            onClick={startAnalysis}
            disabled={analysing}
            title="Katalogbilder ohne Analyse für die Ähnlichkeitssuche analysieren (läuft nach jedem Import auch von selbst)"
            className="rounded-lg border border-sky-800 px-4 py-2 text-sm text-sky-200 hover:bg-sky-900/40 disabled:cursor-not-allowed disabled:border-neutral-800 disabled:text-neutral-500"
          >
            {analysing ? "Analyse läuft …" : `${formatCount(stats.unanalysed)} fehlende analysieren`}
          </button>
        )}
      </form>

      {analysis && <JobBanner job={analysis} onCancel={cancelAnalysis} />}
      {job && <JobBanner job={job} onCancel={cancelScan} />}
      {error && <p className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>}

      {result && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className="text-neutral-300">
            <strong>{result.groups.length}</strong> Gruppen · {allFiles.length} Dateien · {result.image_count} Bilder
            verglichen{byName ? "" : ` (${result.encoded} neu analysiert)`} in{" "}
            <span className="font-mono">{result.scope}</span>
            {(result.variant_pairs ?? 0) > 0 && (
              <span
                className="text-neutral-500"
                title="Paare aus demselben Varianten-Ordner oder derselben Variantengruppe meldet der Scan nicht"
              >
                {" "}
                · {formatCount(result.variant_pairs ?? 0)} Variantenpaare übergangen
              </span>
            )}
          </span>
          {message && <span className="text-emerald-400">{message}</span>}
          <div className="ml-auto flex gap-2">
            <button
              type="button"
              onClick={() => setSelected(new Set(result.groups.flatMap((group) => group.slice(1).map((f) => f.image_id))))}
              disabled={!result.groups.length}
              className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800 disabled:opacity-40"
            >
              Alle außer bester markieren
            </button>
            <button
              type="button"
              onClick={() => void openCompare(allFiles.filter((f) => selected.has(f.image_id)))}
              disabled={selected.size < 2 || selected.size > COMPARE_MAX}
              title="2 bis 4 markierte Bilder nebeneinander vergleichen"
              className="rounded-lg border border-amber-800 px-3 py-1.5 text-amber-200 hover:bg-amber-900/40 disabled:border-neutral-800 disabled:text-neutral-600"
            >
              ⧉ Markierte vergleichen
            </button>
            {!byName && (
              <button
                type="button"
                onClick={() => void markVariants(allFiles.filter((f) => selected.has(f.image_id)))}
                disabled={selected.size < 2}
                title="Die markierten Bilder sind gewollte Varianten: der Scan meldet sie nicht mehr untereinander (eine Kopie anderswo weiterhin)"
                className="rounded-lg border border-teal-800 px-3 py-1.5 text-teal-100 hover:bg-teal-900/40 disabled:border-neutral-800 disabled:text-neutral-600"
              >
                ≠ Markierte sind Varianten
              </button>
            )}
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
              onClick={deleteSelected}
              disabled={!selected.size || protectedFiles}
              title={protectedFiles ? PROTECTED_HINT : undefined}
              className="rounded-lg bg-red-600 px-3 py-1.5 font-medium text-white hover:bg-red-500 disabled:bg-neutral-800 disabled:text-neutral-500"
            >
              {selected.size} löschen ({formatBytes(selectedBytes)})
            </button>
          </div>
        </div>
      )}

      {result && result.groups.length === 0 && (
        <p className="py-16 text-center text-neutral-400">
          {byName ? "Keine gleichen Dateinamen gefunden." : "Keine Duplikate gefunden."} 🎉
        </p>
      )}
      {!result && !busy && (
        <p className="py-16 text-center text-neutral-500">
          Links Ordner und Tags, oben weitere Filter wählen und scannen – Bilder werden mit ResNet-50 analysiert, bereits
          gespeicherte Analysen werden wiederverwendet; „Vergleichen nach Dateiname“ findet gleich benannte Dateien in
          verschiedenen Ordnern. Ordner außerhalb des Katalogs vorher im Tab „Ordner“ aufnehmen.
        </p>
      )}
      {result?.groups.map((group, g) => (
        <section key={group[0].path} className="rounded-xl border border-neutral-800 bg-neutral-900/60 p-4">
          <h2 className="mb-3 flex items-center gap-3 text-sm text-neutral-400">
            Gruppe {g + 1} · {group.length} Bilder
            {byName && <span className="font-mono text-neutral-200">„{group[0].name}“</span>}
            <button
              type="button"
              onClick={() => onShowGroup(group.map((f) => f.path))}
              className="text-xs text-sky-400 hover:text-sky-300"
              title="Im Katalog bewerten, taggen oder ablehnen"
            >
              Im Katalog zeigen →
            </button>
            <button
              type="button"
              onClick={() => void openCompare(group)}
              className="text-xs text-amber-300 hover:text-amber-200"
              title={
                group.length > COMPARE_MAX
                  ? `Die ${COMPARE_MAX} besten Bilder der Gruppe nebeneinander vergleichen`
                  : "Die Bilder der Gruppe nebeneinander vergleichen"
              }
            >
              ⧉ Vergleichen
            </button>
            {!byName && (
              <button
                type="button"
                onClick={() => void markVariants(group)}
                className="text-xs text-teal-300 hover:text-teal-200"
                title="Die Bilder der Gruppe sind gewollte Varianten (z. B. einer Serie): der Scan meldet sie nicht mehr untereinander"
              >
                ≠ Keine Duplikate
              </button>
            )}
          </h2>
          <div className="flex flex-wrap gap-3">
            {group.map((file, i) => (
              <DuplicateTile
                key={file.path}
                file={file}
                keep={i === 0}
                selected={selected.has(file.image_id)}
                onToggle={() => toggle(file.image_id)}
                onOpen={() => setLightbox({ files: group, index: i })}
                onSimilar={() => onSimilar(file)}
              />
            ))}
          </div>
        </section>
      ))}

      {compare && (
        <Suspense fallback={null}>
          <CompareView images={compare} onEdit={(ids, change) => void editCompared(ids, change)} onClose={() => setCompare(null)} />
        </Suspense>
      )}
      {lightbox && (
        <Lightbox
          items={items}
          index={lightbox.index}
          onIndex={(index) => setLightbox((lb) => lb && { ...lb, index })}
          onClose={() => setLightbox(null)}
        />
      )}
    </div>
  );
}
