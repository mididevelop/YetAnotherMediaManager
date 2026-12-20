import { formatCount } from "@yamm/ui";
import { useState } from "react";
import { catalogApi, jobsApi } from "../api";
import { useFeature } from "../catalog";
import { useJob } from "../hooks/useJob";
import { useRequest } from "../hooks/useRequest";
import { useWatch, watchOf } from "../hooks/useWatch";
import type { CatalogJob } from "../types";
import { confirmDialog } from "./Dialogs";


interface DarktableProps {
  /** Darktable database the import reads (`null` while loading). */
  library: string | null;
  onImported: (job: CatalogJob) => void;
}

/** "…/Local/darktable/library.db": the file and two folders above it. */
function shortPath(path: string): string {
  const parts = path.split(/[\\/]/).filter(Boolean);
  return parts.length > 3 ? `…/${parts.slice(-3).join("/")}` : path;
}

/** What a running Darktable import is doing (`progress.step` of the job). */
function darktableStep(progress: CatalogJob["progress"]): string {
  const p = progress ?? {};
  switch (p.step) {
    case "read":
      return "Lese Darktable-Datenbank …";
    case "images":
      return `Bilder ${formatCount(p.checked)}/${formatCount(p.total)} · ${formatCount(p.imported)} neu`;
    case "tags":
      return `Tags anlegen · ${formatCount(p.imported)} neue Bilder`;
    case "links":
      return `Tag-Zuordnungen ${formatCount(p.image_tags)}/${formatCount(p.image_tags_total)}`;
    case "commit":
      return "Speichere …";
    default:
      return "Kopiere Darktable-Datenbank …";
  }
}

/** One-time import of the Darktable library (additive: never overwrites YAMM data); in the ⚙ menu. */
export function DarktableImport({ library, onImported }: DarktableProps) {
  const { job, error, start, running } = useJob("darktable-import", onImported);
  const result = job?.status === "done" ? job.result : null;

  async function run() {
    const ok = await confirmDialog(
      "Bilder aus Darktable importieren?\n\n" +
        `Quelle: ${library ?? "(unbekannt)"}\n\n` +
        "Nur Bilder, die noch nicht im Katalog sind, werden hinzugefügt. " +
        "Bewertungen, Tags und andere Änderungen in YAMM bleiben unverändert; Darktable wird nur gelesen.",
      { title: "Darktable-Import", confirmLabel: "Importieren" },
    );
    if (ok) start(catalogApi.importDarktable);
  }

  return (
    <div className="flex flex-col px-3 py-2 text-xs">
      <button
        type="button"
        role="menuitem"
        onClick={() => void run()}
        disabled={running}
        className="-mx-3 -my-1 rounded-md px-3 py-1 text-left text-sm text-neutral-100 hover:bg-neutral-800 disabled:opacity-60"
        title={library ? `Quelle: ${library}` : undefined}
      >
        {running ? "Importiere aus Darktable …" : "⇧ Aus Darktable importieren …"}
      </button>
      {library && (
        <p className="truncate font-mono text-neutral-500" title={library} aria-label="Darktable-Datenbank">
          {shortPath(library)}
        </p>
      )}
      {job?.status === "queued" && (
        <p className="text-amber-300/80" role="status">
          Wartet, bis die laufende Aufgabe fertig ist …
        </p>
      )}
      {job?.status === "running" && (
        <p className="text-sky-300" role="status">
          {darktableStep(job.progress)}
        </p>
      )}
      {result && (
        <p className="text-neutral-500">
          Letzter Import: {formatCount(result.images)} neue Bilder ({formatCount(result.existing_images)} schon im
          Katalog), {formatCount(result.tags)} neue Tags
          {typeof result.series === "number" && result.series > 0 && `, ${formatCount(result.series)} Serien aus Darktable-Gruppen`}
          {Number(result.skipped_raw) > 0 && `, ${formatCount(result.skipped_raw)} RAW-Bilder übergangen (Katalogtyp ohne RAW)`}
          {Number(result.paired) > 0 && `, ${formatCount(result.paired)} RAW+JPEG-Paare`}
          {Array.isArray(result.pair_conflicts) && result.pair_conflicts.length > 0 && (
            <span className="text-amber-300" title={result.pair_conflicts.join("\n")}>
              , bei {formatCount(result.pair_conflicts.length)} Paaren abweichende JPEG-Bewertung verworfen
            </span>
          )}
        </p>
      )}
      {error && <p className="truncate text-red-300" title={error}>{error}</p>}
    </div>
  );
}

interface FolderProps {
  folder: string;
  onImported: (job: CatalogJob) => void;
  /** Start the import as if the button was pressed whenever this changes (context menu; 0: never). */
  request?: number;
}

/** Adds the images of a folder to the catalog (with XMP sidecar metadata, if present). */
export function FolderImport({ folder, onImported, request = 0 }: FolderProps) {
  const [recursive, setRecursive] = useState(true);
  const { job, error, start, running } = useJob("folder-import", onImported);
  useRequest(request, () => {
    if (!running) start(() => catalogApi.importFolder(folder, recursive));
  });
  const watch = useWatch(onImported);
  const watched = watchOf(watch.state, folder);
  const progress = job?.progress;
  const result = job?.status === "done" && job.params.folder === folder ? job.result : null;
  const cancelled = job?.status === "cancelled" && job.params.folder === folder ? job.progress : null;
  const [cancelling, setCancelling] = useState(false);
  const rawReason = useFeature("raw")
    ? "Dem Server fehlt das Extra raw (uv sync --extra raw)"
    : "Der Katalogtyp führt keine RAW-Dateien";

  async function cancel() {
    if (!job) return;
    setCancelling(true);
    try {
      await jobsApi.cancel(job.id);
    } finally {
      setCancelling(false);
    }
  }

  async function toggleWatch() {
    if (watched) {
      const ok = await confirmDialog(`Ordner nicht mehr überwachen?\n\n${watched.path}\n\nDie Bilder bleiben im Katalog.`, {
        title: "Überwachung beenden",
        confirmLabel: "Beenden",
      });
      if (ok) void watch.remove(watched.id);
      return;
    }
    const ok = await confirmDialog(
      `Ordner überwachen?\n\n${folder}${recursive ? " (mit Unterordnern)" : ""}\n\n` +
        "Neue Bilder darin kommen von selbst in den Katalog" +
        (watch.state && watch.state.interval_minutes > 0 ? ` (Prüfung alle ${watch.state.interval_minutes} min)` : "") +
        ". Bilder, die noch nicht im Katalog sind, werden gleich aufgenommen.",
      { title: "Ordner überwachen", confirmLabel: "Überwachen" },
    );
    if (ok) void watch.add(folder, recursive);
  }

  return (
    <div className="flex flex-wrap items-center gap-3 text-xs">
      <label className="flex items-center gap-1.5 text-neutral-400">
        <input
          type="checkbox"
          checked={recursive}
          onChange={(e) => setRecursive(e.target.checked)}
          className="size-3.5 accent-sky-500"
        />
        Unterordner
      </label>
      <button
        type="button"
        onClick={() => start(() => catalogApi.importFolder(folder, recursive))}
        disabled={running}
        className="rounded-md bg-sky-700 px-3 py-1.5 font-medium text-white hover:bg-sky-600 disabled:bg-neutral-700"
      >
        {running ? `Nehme auf … ${formatCount(progress?.checked)}/${formatCount(progress?.total)}` : "In Katalog aufnehmen"}
      </button>
      {running && job && (
        <button
          type="button"
          onClick={() => void cancel()}
          disabled={cancelling}
          title="Der Import hält nach dem laufenden Block an; was bis dahin aufgenommen ist, bleibt im Katalog"
          className="rounded-md border border-red-900 px-2.5 py-1.5 text-red-200 hover:bg-red-950 disabled:opacity-50"
        >
          {cancelling ? "Bricht ab …" : "Abbrechen"}
        </button>
      )}
      <button
        type="button"
        onClick={() => void toggleWatch()}
        disabled={watch.busy || (watched !== null && watched.path !== folder)}
        className={`rounded-md border px-3 py-1.5 font-medium disabled:opacity-60 ${watched ? "border-sky-700 text-sky-300 hover:border-red-800 hover:text-red-300" : "border-neutral-700 text-neutral-300 hover:border-neutral-500"}`}
        title={
          watched === null
            ? "Neue Bilder in diesem Ordner von selbst aufnehmen"
            : watched.path === folder
              ? "Wird überwacht – klicken zum Beenden"
              : `Überwacht über ${watched.path}`
        }
      >
        {watched ? "◉ Überwacht" : "◎ Überwachen"}
      </button>
      {result && (
        <span className="text-neutral-400">
          {formatCount(result.imported)} neu · {formatCount(result.already_known)} schon im Katalog
          {Number(result.variants) > 0 && ` · ${formatCount(result.variants)} Varianten (PNG/WebP) nicht aufgenommen`}
          {Number(result.variants_removed) > 0 && ` · ${formatCount(result.variants_removed)} früher aufgenommene Varianten entfernt`}
          {Number(result.with_sidecar) > 0 && ` · ${formatCount(result.with_sidecar)} mit XMP-Daten`}
          {Number(result.paired) > 0 && ` · ${formatCount(result.paired)} RAW+JPEG-Paare`}
          {Number(result.videos_to_convert) > 0 && (
            <span className="text-amber-300" title="Der Browser spielt diese Videos erst nach einer Umwandlung ab; Filter „Videos zum Umwandeln“ zeigt sie">
              {" "}
              · {formatCount(result.videos_to_convert)} Videos zum Umwandeln
            </span>
          )}
          {Number(result.unpaired) > 0 && ` · ${formatCount(result.unpaired)} RAW+JPEG als zwei Einträge`}
          {Number(result.with_prompt) > 0 && ` · ${formatCount(result.with_prompt)} mit Prompt`}
          {Number(result.failed) > 0 && <span className="text-red-300"> · {formatCount(result.failed)} nicht lesbar</span>}
          {Number(result.skipped_raw) > 0 && (
            <span className="text-amber-300" title={rawReason}>
              {" "}
              · {formatCount(result.skipped_raw)} RAW-Dateien nicht aufgenommen
            </span>
          )}
        </span>
      )}
      {cancelled && (
        <span className="text-amber-300">
          Import abgebrochen: {formatCount(cancelled.imported)} aufgenommen, {formatCount(cancelled.checked)} von {formatCount(cancelled.total)} geprüft
        </span>
      )}
      {error && <span className="text-red-300">{error}</span>}
      {watch.error && <span className="text-red-300">{watch.error}</span>}
    </div>
  );
}
