import { formatCount } from "@yamm/ui";
import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { jobsApi } from "../api";
import type { JobDetail, JobsOverview } from "../types";
import { confirmDialog } from "./Dialogs";

/** Poll intervals: with the dialog open, with jobs running, and otherwise. */
const OPEN_MS = 1500;
const ACTIVE_MS = 3000;
const IDLE_MS = 20_000;
/** Address that opens the job overview directly (`…/#jobs`). */
export const JOBS_HASH = "#jobs";
const SEEN_KEY = "yamm.jobs.seen";

/** German names of the job kinds; unknown kinds show their key. */
const KINDS: Record<string, string> = {
  "darktable-import": "Darktable-Import",
  "folder-import": "Ordner-Import",
  maintenance: "Katalog prüfen",
  names: "Namen suchen und taggen",
  "video-check": "Videos auf Browser-Wiedergabe prüfen",
  "size-check": "Dateigrößen einlesen",
  "prompt-import": "Prompt-Import",
  "xmp-export": "XMP-Export",
  "zip-export": "Zip-Export",
  "zip-import": "Zip-Import",
  "file-move": "Dateien verschieben",
  "folder-split": "Ordner aufteilen",
  "folder-delete": "Ordner löschen",
  "psd-convert": "PSD → JPEG",
  "file-repair": "Dateien reparieren",
  "file-rename": "Dateinamen vereinheitlichen",
  "rename-revert": "Umbenennung zurücknehmen",
  hotfolder: "Hotfolder",
  backup: "Sicherung",
  backup_verify: "Sicherung prüfen",
  db_maintenance: "Datenbank-Wartung",
  trash_empty: "Papierkorb leeren",
  upscale: "Hochskalieren",
  video_upscale: "Videos hochskalieren",
  playback: "Video umwandeln",
  gifjoin: "GIFs zusammenführen",
  imagevideo: "Video aus Bildern",
  duplicate_scan: "Duplikat-Scan",
  duplicate_analysis: "Analyse für die Ähnlichkeitssuche",
  clip_analysis: "Analyse für die Inhaltssuche",
  phrase_analysis: "Prompt-Phrasen für die Abdeckung",
  captions: "Beschreiben (KI)",
  tag_proposals: "Tag-Vorschläge (KI)",
  topic_names: "Themennamen (KI)",
  prompt_conversions: "Prompt umwandeln (KI)",
};

/** German labels of common progress counters and parameters. */
const LABELS: Record<string, string> = {
  imported: "aufgenommen",
  already_known: "schon bekannt",
  checked: "geprüft",
  failed: "fehlgeschlagen",
  missing: "fehlen",
  newly_missing: "neu fehlend",
  found_again: "wiedergefunden",
  thumbnails_created: "Vorschaubilder erstellt",
  thumbnail_errors: "Vorschaufehler",
  thumbnails_removed: "Vorschaubilder entfernt",
  thumbnails: "Vorschaubilder",
  damage_changed: "Schaden geändert",
  prompts_forgotten: "Prompts vergessen",
  companions_dropped: "JPEGs von RAW-Paaren verschwunden",
  paired: "RAW+JPEG-Paare",
  unpaired: "RAW+JPEG als zwei Einträge",
  ambiguous: "mehrdeutige RAW-Namen",
  skipped_raw: "RAW-Dateien übergangen",
  image_tags: "Bild-Tags",
  image_tags_total: "Bild-Tags gesamt",
  truncated: "abgeschnitten",
  variants: "Varianten",
  variants_removed: "Varianten entfernt",
  with_sidecar: "mit XMP",
  videos_to_convert: "Videos zum Umwandeln",
  videos_checked: "Videos geprüft",
  with_prompt: "mit Prompt",
  prompts: "Prompts",
  phrases: "Phrasen",
  images: "Bilder",
  tags: "Tags",
  topics: "Themen",
  proposed: "neue Namen",
  assigned: "Tags vergeben",
  tagged: "Bilder getaggt",
  written: "geschrieben",
  skipped: "übersprungen",
  skipped_missing: "fehlend übersprungen",
  converted: "umgewandelt",
  trashed: "im Papierkorb",
  folders: "Ordner",
  freed: "Bytes freigegeben",
  errors: "Fehler",
  auto: "automatisch",
  encoded: "analysiert",
  reused: "wiederverwendet",
  unreadable: "unlesbar",
  frames: "Frames",
  fps: "Bilder/s",
  seconds: "Sekunden",
  processed: "bearbeitet",
  new: "neu",
  updated: "geändert",
  unchanged: "unverändert",
  linked: "verknüpft",
  unmatched: "ohne Bild",
  dated: "datiert",
  files: "Dateien",
  archives: "Archive",
  duplicates: "Duplikate",
  sidecars: "Begleitdateien",
  catalog: "Katalogbilder",
  folder: "Ordner",
  path: "Pfad",
  parent: "Ordner",
  target: "Ziel",
  name: "Name",
  recursive: "mit Unterordnern",
  model: "Modell",
  scale: "Faktor",
  output_dir: "Ausgabe",
  trash: "Papierkorb",
  library: "Bibliothek",
  limit: "Höchstzahl",
  database: "Datenbank",
  pruned_embeddings: "verwaiste Embeddings gelöscht",
  tables: "Tabellen",
  waiting_embeddings: "Embeddings in der Frist",
  pruned_removed_files: "Einträge verschwundener Dateien vergessen",
  pruned_undo: "abgelaufene Verlaufseinträge gelöscht",
  reindexed: "Index neu aufgebaut",
  size_before: "Bytes vorher",
  size_after: "Bytes nachher",
};

/** Steps that need an explanation; others are shown by their own name. */
const PHASES: Record<string, string> = {
  paused: "pausiert, eine andere Analyse geht vor",
  variants: "Prompt-Texte mit den gezeigten Varianten",
};

/** Counters the summary shows already. */
const SUMMARISED = new Set(["total", "done", "fraction", "seconds", "eta_seconds", "current", "phase", "step", "plan"]);


/** "45 s", "12 min", "1 h 5 min" */
function span(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

function clock(iso: string | null): string {
  if (!iso) return "–";
  const date = new Date(iso);
  const today = new Date().toDateString() === date.toDateString();
  return date.toLocaleString("de-DE", today ? { timeStyle: "short" } : { dateStyle: "short", timeStyle: "short" });
}

export const kindLabel = (kind: string) => KINDS[kind] ?? kind;

/** Remaining time: the job's own estimate, else extrapolated from the share done. */
function remaining(job: JobDetail): number | null {
  if (job.eta_seconds != null) return job.eta_seconds;
  if (job.fraction && job.fraction > 0.02 && job.seconds) return (job.seconds * (1 - job.fraction)) / job.fraction;
  return null;
}

/** Short text of a parameter value; `null` hides it. */
function paramText(value: unknown): string | null {
  if (value === null || value === undefined || value === "" || value === false) return null;
  if (value === true) return "ja";
  if (Array.isArray(value)) {
    if (value.length === 0) return null;
    return value.length <= 3 && value.every((v) => typeof v === "string") ? value.join(", ") : `${formatCount(value.length)} Einträge`;
  }
  if (typeof value === "object") return null;
  return typeof value === "number" ? formatCount(value) : String(value);
}

/** Non-zero counters of a progress or result object (beyond the summary). */
function counters(data: unknown): [string, string][] {
  if (!data || typeof data !== "object" || Array.isArray(data)) return [];
  const out: [string, string][] = [];
  for (const [key, value] of Object.entries(data as Record<string, unknown>)) {
    if (SUMMARISED.has(key)) continue;
    if (typeof value === "number" && value !== 0) out.push([LABELS[key] ?? key, formatCount(value)]);
    else if (Array.isArray(value) && value.length > 0 && key !== "items" && key !== "image_ids")
      out.push([LABELS[key] ?? key, formatCount(value.length)]);
  }
  return out;
}

/** Messages a job collected (`errors`, `failed` as path → reason). */
function problems(data: unknown): string[] {
  if (!data || typeof data !== "object" || Array.isArray(data)) return [];
  const record = data as Record<string, unknown>;
  const list = Array.isArray(record.errors) ? record.errors.map(String) : [];
  if (record.failed && typeof record.failed === "object" && !Array.isArray(record.failed)) {
    list.push(...Object.entries(record.failed as Record<string, unknown>).map(([path, why]) => `${path}: ${String(why)}`));
  }
  return list;
}

const STATUS: Record<JobDetail["status"], { text: string; className: string }> = {
  queued: { text: "wartet", className: "text-amber-300" },
  running: { text: "läuft", className: "text-sky-300" },
  done: { text: "fertig", className: "text-emerald-300" },
  failed: { text: "fehlgeschlagen", className: "text-red-300" },
  cancelled: { text: "abgebrochen", className: "text-neutral-400" },
};

interface JobActions {
  onCancel: (job: JobDetail) => void;
  onRemove: (job: JobDetail) => void;
}

function JobCard({ job, onCancel, onRemove }: { job: JobDetail } & JobActions) {
  const [open, setOpen] = useState(false);
  const active = job.status === "queued" || job.status === "running";
  const eta = active ? remaining(job) : null;
  const params = Object.entries(job.params)
    .map(([key, value]) => [LABELS[key] ?? key, paramText(value)] as const)
    .filter((entry): entry is readonly [string, string] => entry[1] !== null);
  const data = active ? job.progress : (job.result ?? job.progress);
  const counts = counters(data);
  const messages = problems(data);
  const status = STATUS[job.status];
  return (
    <li className="flex flex-col gap-1.5 py-3" data-status={job.status}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="font-medium text-neutral-100">{kindLabel(job.kind)}</span>
        <span className={`text-xs ${status.className}`}>
          {status.text}
          {job.status === "queued" && job.position != null && ` (${job.position === 0 ? "als Nächstes" : `${job.position} davor`})`}
        </span>
        <span className="text-xs text-neutral-500">{job.queue}</span>
        <span className="ml-auto text-xs text-neutral-500">
          {active
            ? job.started_at
              ? `seit ${clock(job.started_at)} · ${span(job.seconds ?? 0)}`
              : `eingereiht ${clock(job.created_at)}`
            : `${clock(job.finished_at)}${job.seconds != null ? ` · Dauer ${span(job.seconds)}` : ""}`}
        </span>
        {job.cancellable && (
          <button
            type="button"
            onClick={() => onCancel(job)}
            className="rounded border border-red-900 px-2 py-0.5 text-xs text-red-200 hover:bg-red-950"
          >
            Abbrechen
          </button>
        )}
        <button
          type="button"
          onClick={() => onRemove(job)}
          title={active ? "Job stoppen und aus der Liste entfernen" : "Aus der Liste und der Datenbank entfernen"}
          aria-label={`${kindLabel(job.kind)} entfernen`}
          className="rounded px-1.5 py-0.5 text-xs text-neutral-500 hover:bg-neutral-800 hover:text-red-300"
        >
          🗑
        </button>
      </div>
      {job.status === "running" && (
        <div className="flex items-center gap-3 text-xs text-neutral-400">
          <div
            className="h-2 flex-1 overflow-hidden rounded bg-neutral-800"
            role="progressbar"
            aria-label={`Fortschritt ${kindLabel(job.kind)}`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={job.fraction != null ? Math.round(job.fraction * 100) : undefined}
          >
            {job.fraction != null ? (
              <div className="h-full bg-sky-500 transition-[width]" style={{ width: `${job.fraction * 100}%` }} />
            ) : (
              <div className="h-full w-1/3 animate-pulse bg-sky-700" />
            )}
          </div>
          <span className="shrink-0 tabular-nums">
            {job.total != null && job.done != null ? `${formatCount(job.done)} / ${formatCount(job.total)}` : ""}
            {job.fraction != null && ` · ${Math.round(job.fraction * 100)} %`}
            {eta != null && ` · noch ca. ${span(eta)}`}
          </span>
        </div>
      )}
      {(job.phase || job.current) && active && (
        <p className="truncate text-xs text-neutral-400" title={job.current ?? undefined}>
          {job.phase && <span className="mr-2 rounded bg-neutral-800 px-1.5 font-mono">{PHASES[job.phase] ?? job.phase}</span>}
          {job.current && <span className="font-mono">{job.current}</span>}
        </p>
      )}
      {job.error && <p className="text-xs break-words text-red-300">{job.error}</p>}
      {(params.length > 0 || counts.length > 0 || messages.length > 0) && (
        <button
          type="button"
          onClick={() => setOpen(!open)}
          className="self-start text-xs text-neutral-500 hover:text-neutral-300"
          aria-expanded={open}
        >
          {open ? "▾ Details" : `▸ Details${counts.length ? `: ${counts.slice(0, 3).map(([k, v]) => `${v} ${k}`).join(", ")}` : ""}`}
        </button>
      )}
      {open && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 rounded-lg bg-neutral-950/60 p-2 text-xs">
          {params.map(([key, value]) => (
            <div key={`p-${key}`} className="contents">
              <dt className="text-neutral-500">{key}</dt>
              <dd className="font-mono break-all text-neutral-300">{value}</dd>
            </div>
          ))}
          {counts.map(([key, value]) => (
            <div key={`c-${key}`} className="contents">
              <dt className="text-neutral-500">{key}</dt>
              <dd className="text-neutral-200 tabular-nums">{value}</dd>
            </div>
          ))}
          {messages.length > 0 && (
            <>
              <dt className="text-red-400">Fehler</dt>
              <dd>
                <ul className="max-h-32 overflow-y-auto font-mono break-all text-red-300">
                  {messages.slice(0, 50).map((m) => (
                    <li key={m}>{m}</li>
                  ))}
                </ul>
              </dd>
            </>
          )}
          <dt className="text-neutral-500">Job</dt>
          <dd className="font-mono text-neutral-500">
            {job.id} · eingereiht {clock(job.created_at)}
          </dd>
        </dl>
      )}
    </li>
  );
}

function JobsDialog({
  jobs,
  error,
  onCancel,
  onRemove,
  onClear,
  onClose,
}: JobActions & {
  jobs: JobsOverview | null;
  error: string | null;
  onClear: () => void;
  onClose: () => void;
}) {
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Hintergrundjobs"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-3xl flex-col gap-3 overflow-y-auto rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <div className="flex items-baseline gap-3">
          <h2 className="text-base font-semibold">Hintergrundjobs</h2>
          <span className="text-xs text-neutral-500">aktualisiert sich laufend · direkt aufrufbar unter …/{JOBS_HASH}</span>
          <button
            type="button"
            onClick={onClose}
            className="ml-auto rounded-md px-2 py-0.5 text-lg leading-none text-neutral-400 hover:bg-neutral-800 hover:text-white"
            aria-label="Schließen"
          >
            ✕
          </button>
        </div>
        {error && <p className="rounded bg-red-950/60 p-2 text-xs text-red-200">{error}</p>}
        {!jobs && !error && <p className="text-neutral-500">lädt …</p>}
        {jobs && (
          <>
            <section aria-label="Aktive Jobs">
              <h3 className="text-xs font-semibold tracking-wider text-neutral-400 uppercase">
                Aktiv ({jobs.active.length})
              </h3>
              {jobs.active.length === 0 ? (
                <p className="py-3 text-neutral-500">Gerade läuft nichts.</p>
              ) : (
                <ul className="divide-y divide-neutral-800">
                  {jobs.active.map((job) => (
                    <JobCard key={job.id} job={job} onCancel={onCancel} onRemove={onRemove} />
                  ))}
                </ul>
              )}
            </section>
            <section aria-label="Beendete Jobs">
              <div className="flex items-baseline gap-3">
                <h3 className="text-xs font-semibold tracking-wider text-neutral-400 uppercase">Zuletzt beendet</h3>
                {jobs.finished.length > 0 && (
                  <button
                    type="button"
                    onClick={onClear}
                    className="ml-auto rounded border border-neutral-700 px-2 py-0.5 text-xs text-neutral-400 hover:bg-neutral-800 hover:text-neutral-100"
                  >
                    Verlauf leeren
                  </button>
                )}
              </div>
              {jobs.finished.length === 0 ? (
                <p className="py-3 text-neutral-500">Noch keine.</p>
              ) : (
                <ul className="divide-y divide-neutral-800">
                  {jobs.finished.map((job) => (
                    <JobCard key={job.id} job={job} onCancel={onCancel} onRemove={onRemove} />
                  ))}
                </ul>
              )}
            </section>
          </>
        )}
      </div>
    </div>
  );
}

function seenAt(): number {
  try {
    return Number(localStorage.getItem(SEEN_KEY) ?? 0);
  } catch {
    return 0;
  }
}

function markSeen() {
  try {
    localStorage.setItem(SEEN_KEY, String(Date.now()));
  } catch {
    // private mode: the marker just comes back
  }
}

/**
 * Button in the header with the number of running jobs; opens the overview of all
 * background jobs (also directly via the address `#jobs`). A red dot marks jobs that
 * failed since the overview was last opened.
 */
export function JobsButton() {
  const [jobs, setJobs] = useState<JobsOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(() => window.location.hash === JOBS_HASH);
  const [seen, setSeen] = useState(seenAt);

  const load = useCallback(() => {
    jobsApi
      .list()
      .then((next) => {
        setJobs(next);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  const active = jobs?.active.length ?? 0;
  useEffect(() => {
    load();
    const timer = setInterval(load, open ? OPEN_MS : active ? ACTIVE_MS : IDLE_MS);
    return () => clearInterval(timer);
  }, [load, open, active]);

  useEffect(() => {
    const onHash = () => window.location.hash === JOBS_HASH && setOpen(true);
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (!open) return;
    markSeen();
    setSeen(Date.now());
  }, [open, jobs]);

  const close = useCallback(() => {
    setOpen(false);
    if (window.location.hash === JOBS_HASH) {
      history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }, []);

  async function cancel(job: JobDetail) {
    try {
      await jobsApi.cancel(job.id);
    } catch (e) {
      setError((e as Error).message);
    }
    load();
  }

  async function remove(job: JobDetail) {
    if (job.status === "queued" || job.status === "running") {
      const how =
        job.status === "queued"
          ? "Er startet dann nicht mehr."
          : `Er wird sofort angehalten; was er schon erledigt hat, bleibt, ein angefangener Schritt kann unvollständig sein.${
              job.cancellable ? " (Sauber nach dem laufenden Block hält „Abbrechen“ an.)" : ""
            }`;
      const ok = await confirmDialog(
        `„${kindLabel(job.kind)}“ ${job.status === "queued" ? "wartet" : "läuft gerade"}. ${how} Nach einem Neustart wird er nicht fortgesetzt.`,
        { title: "Job entfernen?", confirmLabel: "Entfernen", danger: true },
      );
      if (!ok) return;
    }
    try {
      await jobsApi.remove(job.id);
    } catch (e) {
      setError((e as Error).message);
    }
    load();
  }

  async function clear() {
    const ok = await confirmDialog("Alle beendeten Jobs werden aus der Liste und der Datenbank gelöscht.", {
      title: "Verlauf leeren?",
      confirmLabel: "Leeren",
      danger: true,
    });
    if (!ok) return;
    try {
      await jobsApi.clear();
    } catch (e) {
      setError((e as Error).message);
    }
    load();
  }

  const failed = jobs?.finished.filter((j) => j.status === "failed" && j.finished_at && Date.parse(j.finished_at) > seen).length ?? 0;
  const running = jobs?.active.find((j) => j.status === "running");
  const title = running
    ? `${kindLabel(running.kind)}${running.fraction != null ? ` ${Math.round(running.fraction * 100)} %` : ""}${
        active > 1 ? ` und ${active - 1} weitere` : ""
      } – Klick zeigt Details`
    : failed
      ? `${failed} Job${failed === 1 ? "" : "s"} fehlgeschlagen – Klick zeigt Details`
      : "Hintergrundjobs: keine aktiv";

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        title={title}
        aria-label={`Hintergrundjobs: ${active} aktiv`}
        className={`relative flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs ${
          active ? "border-sky-800 bg-sky-950/50 text-sky-200 hover:bg-sky-900/50" : "border-neutral-800 text-neutral-500 hover:text-neutral-200"
        }`}
      >
        <span className={active ? "inline-block animate-spin [animation-duration:2s]" : ""} aria-hidden>
          ⟳
        </span>
        {active > 0 ? (
          <span className="tabular-nums">
            {active}
            {running?.fraction != null && <span className="hidden sm:inline"> · {Math.round(running.fraction * 100)} %</span>}
          </span>
        ) : (
          <span className="hidden sm:inline">Jobs</span>
        )}
        {failed > 0 && <span className="absolute -top-1 -right-1 size-2.5 rounded-full bg-red-500" aria-label="fehlgeschlagen" />}
      </button>
      {open && createPortal(<JobsDialog
            jobs={jobs}
            error={error}
            onCancel={(j) => void cancel(j)}
            onRemove={(j) => void remove(j)}
            onClear={() => void clear()}
            onClose={close}
          />, document.body)}
    </>
  );
}
