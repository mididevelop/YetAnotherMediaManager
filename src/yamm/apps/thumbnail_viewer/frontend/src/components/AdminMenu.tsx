import { useEffect, useRef, useState, type ReactNode } from "react";
import { BackupButton } from "./BackupButton";
import { MaintenanceButton } from "./MaintenanceButton";
import { StatusButton } from "./StatusButton";
import { TrashButton } from "./TrashButton";
import { UndoHistoryButton } from "./UndoHistoryButton";

/** What a menu entry reports for the badge on the ⚙ button. */
export type AdminStatus = "ok" | "stale" | "running" | "failed";

interface Props {
  /** Changes when a maintenance job may have been queued elsewhere (an import queues one). */
  maintenanceKey: number;
  /** A finished maintenance run changed missing flags. */
  onMaintenanceChanged: () => void;
  /** Entries of the current view above the catalog-wide ones (e.g. the export); gets a close function. */
  view?: (close: () => void) => ReactNode;
  /** The (one-time) Darktable import, last in the menu; stays mounted like the rest. */
  importer?: ReactNode;
}

const BADGE: Record<Exclude<AdminStatus, "ok">, { className: string; title: string }> = {
  failed: { className: "bg-red-500", title: "Fehler – Menü öffnen" },
  running: { className: "animate-pulse bg-sky-400", title: "Läuft gerade" },
  stale: { className: "bg-amber-400", title: "Hinweis – Menü öffnen" },
};

/** The worst of several states: failed > running > stale > ok. */
function worst(...states: AdminStatus[]): AdminStatus {
  for (const s of ["failed", "running", "stale"] as const) if (states.includes(s)) return s;
  return "ok";
}

/**
 * ⚙ menu for catalog-wide jobs: database backup, the file check with thumbnails, the
 * trash, the undo history and the status page, below entries of the current view (the catalog's export),
 * last the Darktable import.
 * The entries stay mounted while the menu is closed, so their dialogs and polling go on;
 * a dot on the button shows a failed, running or overdue job.
 */
export function AdminMenu({ maintenanceKey, onMaintenanceChanged, view, importer }: Props) {
  const [open, setOpen] = useState(false);
  const [backup, setBackup] = useState<AdminStatus>("ok");
  const [check, setCheck] = useState<AdminStatus>("ok");
  const [health, setHealth] = useState<AdminStatus>("ok");
  const ref = useRef<HTMLDivElement>(null);
  const status = worst(backup, check, health);

  useEffect(() => {
    if (!open) return;
    function onDown(event: MouseEvent) {
      if (ref.current && !ref.current.contains(event.target as Node)) setOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label="Verwaltung"
        title={status === "ok" ? "Verwaltung: Sicherung, Prüfen & Vorschaubilder" : BADGE[status].title}
        className="relative rounded-md border border-neutral-700 px-2.5 py-1 text-base leading-none text-neutral-200 hover:bg-neutral-800"
      >
        ⚙
        {status !== "ok" && (
          <span className={`absolute -top-1 -right-1 size-2.5 rounded-full ring-2 ring-neutral-950 ${BADGE[status].className}`} />
        )}
      </button>
      <div
        role="menu"
        className={`absolute right-0 z-40 mt-1 w-80 max-w-[calc(100vw-1.5rem)] flex-col gap-1 rounded-lg border border-neutral-700 bg-neutral-900 p-1.5 shadow-xl ${open ? "flex" : "hidden"}`}
      >
        {view && (
          <>
            {view(() => setOpen(false))}
            <hr className="my-1 border-neutral-800" />
          </>
        )}
        <BackupButton onStatus={setBackup} onOpened={() => setOpen(false)} />
        <MaintenanceButton
          refreshKey={maintenanceKey}
          onChanged={onMaintenanceChanged}
          onStatus={setCheck}
        />
        <TrashButton onOpened={() => setOpen(false)} />
        <UndoHistoryButton onOpened={() => setOpen(false)} />
        <StatusButton onStatus={setHealth} onOpened={() => setOpen(false)} />
        {importer && (
          <>
            <hr className="my-1 border-neutral-800" />
            {importer}
          </>
        )}
      </div>
    </div>
  );
}
