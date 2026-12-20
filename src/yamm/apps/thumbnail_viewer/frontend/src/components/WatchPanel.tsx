import { formatCount } from "@yamm/ui";
import { jobActive } from "../hooks/useJob";
import type { useWatch } from "../hooks/useWatch";
import type { WatchFolder } from "../types";
import { confirmDialog } from "./Dialogs";
import { FoldHeading, useFolded } from "./Fold";

const shortFolder = (folder: string) => folder.split("/").filter(Boolean).slice(-2).join("/");
const isHotfolder = (folder: WatchFolder) => folder.path.split("/").pop()?.toLowerCase() === "hotfolder";
const time = (iso: string) => new Date(iso).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });

function status(folder: WatchFolder): string {
  if (!folder.checked_at) return "noch nicht geprüft";
  const found = folder.found > 0 ? ` · ${formatCount(folder.found)} neu` : "";
  return `geprüft ${time(folder.checked_at)}${found}`;
}

/** The watched folders of the catalog: new images in them are imported on their own. */
export function WatchPanel({ watch }: { watch: ReturnType<typeof useWatch> }) {
  const [folded, toggle] = useFolded("watch");
  const { state, error, busy } = watch;
  if (!state || state.folders.length === 0) return null;
  const job = state.job;
  const importing = jobActive(job);
  const hot = state.hotfolder_job;
  const hotResult = hot?.status === "done" ? hot.result : null;
  const hotErrors = Array.isArray(hotResult?.errors) ? hotResult.errors : [];

  async function stop(folder: WatchFolder) {
    const ok = await confirmDialog(
      `Ordner nicht mehr überwachen?\n\n${folder.path}\n\nDie Bilder bleiben im Katalog.`,
      { title: "Überwachung beenden", confirmLabel: "Beenden" },
    );
    if (ok) void watch.remove(folder.id);
  }

  return (
    <section className="shrink-0 border-b border-neutral-800 p-2" aria-label="Überwachte Ordner">
      <div className="flex items-center gap-2 px-1 pb-1">
        <FoldHeading folded={folded} onToggle={toggle}>
          Überwacht
          {folded && <span className="ml-1 font-normal tracking-normal normal-case">· {state.folders.length}</span>}
        </FoldHeading>
        {!folded && (
          <button
            type="button"
            onClick={() => void watch.check()}
            disabled={busy || importing}
            className="ml-auto text-xs text-neutral-400 hover:text-neutral-200 disabled:opacity-50"
            title={
              state.interval_minutes > 0
                ? `Prüft alle ${state.interval_minutes} min von selbst`
                : "Prüft nur auf Knopfdruck (<Watch> IntervalMinutes = 0)"
            }
          >
            {busy ? "prüfe …" : "↻ Jetzt prüfen"}
          </button>
        )}
      </div>
      {!folded && (
        <>
          <ul className="text-sm">
            {state.folders.map((f) => (
              <li key={f.id} className="group flex items-start gap-2 rounded-md px-2 py-1 hover:bg-neutral-800">
                <span className="min-w-0 flex-1" title={f.path}>
                  <span className="block truncate text-neutral-300">
                    {shortFolder(f.path)}
                    {f.recursive && <span className="text-neutral-500" title="mit Unterordnern"> /…</span>}
                  </span>
                  {f.error ? (
                    <span className="block truncate text-xs text-red-300" title={f.error}>
                      nicht erreichbar
                    </span>
                  ) : (
                    <span className="block text-xs text-neutral-500">{status(f)}</span>
                  )}
                  {isHotfolder(f) && hot && hot.params.folder === f.path && (
                    <span className="block text-xs text-neutral-500" aria-label="Hotfolder">
                      {jobActive(hot)
                        ? "entpackt und sortiert …"
                        : hot.status === "failed"
                          ? <span className="text-red-300" title={hot.error ?? ""}>Hotfolder: {hot.error}</span>
                          : hotResult &&
                            `zuletzt ${formatCount(hotResult.archives)} Archive · ${formatCount(hotResult.images)} Bilder` +
                              (Number(hotResult.duplicates) > 0 ? ` · ${formatCount(hotResult.duplicates)} doppelt` : "")}
                      {hotErrors.map((e) => (
                        <span key={e} className="block truncate text-red-300" title={e}>
                          {e}
                        </span>
                      ))}
                    </span>
                  )}
                </span>
                <button
                  type="button"
                  onClick={() => void stop(f)}
                  className="text-neutral-500 opacity-0 group-hover:opacity-100 hover:text-red-300 focus:opacity-100"
                  aria-label={`${f.path} nicht mehr überwachen`}
                  title="Nicht mehr überwachen"
                >
                  ✕
                </button>
              </li>
            ))}
          </ul>
          {importing && job && (
            <p className="px-2 text-xs text-sky-300" role="status">
              Nehme neue Bilder auf … {formatCount(job.progress?.checked)}/{formatCount(job.progress?.total)}
            </p>
          )}
          {error && <p className="truncate px-2 text-xs text-red-300" title={error}>{error}</p>}
        </>
      )}
    </section>
  );
}
