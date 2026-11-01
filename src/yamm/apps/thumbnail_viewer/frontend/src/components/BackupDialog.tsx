import { formatBytes } from "@yamm/ui";
import { useEffect, useState } from "react";
import { backupApi } from "../api";
import type { BackupDirs, BackupOptions, BackupState } from "../types";

interface Props {
  state: BackupState;
  /** The backup state changed (options saved, backup started). */
  onState: (state: BackupState) => void;
  onStart: () => void;
  /** Test-restore the backup of this name into a scratch database. */
  onVerify: (name: string) => void;
  onClose: () => void;
}

const INTERVALS: { hours: number; label: string }[] = [
  { hours: 0, label: "aus" },
  { hours: 6, label: "alle 6 Stunden" },
  { hours: 12, label: "alle 12 Stunden" },
  { hours: 24, label: "täglich" },
  { hours: 72, label: "alle 3 Tage" },
  { hours: 168, label: "wöchentlich" },
];

const dateTime = (iso: string) =>
  new Date(iso).toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "short" });

/** Folder chooser over the server's file system (sub-folders only). */
function FolderBrowser({ start, onChoose }: { start: string; onChoose: (path: string) => void }) {
  const [listing, setListing] = useState<BackupDirs | null>(null);
  const [error, setError] = useState<string | null>(null);

  function open(path?: string) {
    backupApi
      .dirs(path)
      .then((next) => {
        setListing(next);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }

  useEffect(() => open(start), [start]);

  const join = (name: string) => (listing!.path.endsWith("/") ? listing!.path + name : `${listing!.path}/${name}`);
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-neutral-700 bg-neutral-950 p-2" aria-label="Ordnerauswahl">
      {error && <p className="text-xs text-red-300">{error}</p>}
      {listing && (
        <>
          <div className="flex items-center gap-2 text-xs">
            <button
              type="button"
              disabled={!listing.parent}
              onClick={() => listing.parent && open(listing.parent)}
              className="rounded border border-neutral-700 px-2 py-0.5 hover:bg-neutral-800 disabled:opacity-40"
              title="Übergeordneter Ordner"
            >
              ↑
            </button>
            <span className="truncate font-mono text-neutral-300" title={listing.path}>
              {listing.path}
            </span>
            <button
              type="button"
              onClick={() => onChoose(listing.path)}
              className="ml-auto shrink-0 rounded bg-sky-600 px-2 py-0.5 font-medium text-white hover:bg-sky-500"
            >
              Diesen Ordner wählen
            </button>
          </div>
          <ul className="max-h-48 overflow-y-auto text-sm">
            {listing.dirs.map((name) => (
              <li key={name}>
                <button
                  type="button"
                  onClick={() => open(join(name))}
                  className="w-full truncate rounded px-2 py-0.5 text-left text-neutral-200 hover:bg-neutral-800"
                >
                  📁 {name}
                </button>
              </li>
            ))}
            {listing.dirs.length === 0 && <li className="px-2 text-xs text-neutral-500">keine Unterordner</li>}
          </ul>
        </>
      )}
    </div>
  );
}

/**
 * Backup settings and history: target folder (chosen on the server), number kept,
 * schedule, embeddings; "Jetzt sichern" and the list of existing backups.
 */
export function BackupDialog({ state, onState, onStart, onVerify, onClose }: Props) {
  const [options, setOptions] = useState<BackupOptions>(state.options);
  const [browsing, setBrowsing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const changed = JSON.stringify(options) !== JSON.stringify(state.options);
  const job = state.job;
  const running = job?.status === "queued" || job?.status === "running";
  const verifyJob = state.verify_job;
  const verifying = verifyJob?.status === "queued" || verifyJob?.status === "running";

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const next = await backupApi.saveOptions(options);
      onState(next);
      setOptions(next.options);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Datenbank-Sicherung"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-2xl flex-col gap-4 overflow-y-auto rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Datenbank-Sicherung</h2>
        <p className="text-neutral-400">
          Sichert den ganzen Katalog (Bewertungen, Tags, Felder, Prompts, Sammlungen) mit <code>pg_dump</code> aus dem
          Datenbank-Container.
        </p>

        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          <label className="flex flex-col gap-1 text-neutral-300">
            Zielordner
            <span className="flex gap-2">
              <input
                value={options.directory}
                onChange={(e) => setOptions({ ...options, directory: e.target.value })}
                className="min-w-0 flex-1 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1.5 font-mono outline-none focus:border-sky-500"
              />
              <button
                type="button"
                onClick={() => setBrowsing((b) => !b)}
                aria-expanded={browsing}
                className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800"
              >
                Durchsuchen …
              </button>
            </span>
          </label>
          {browsing && (
            <FolderBrowser
              start={options.directory}
              onChoose={(path) => {
                setOptions({ ...options, directory: path });
                setBrowsing(false);
              }}
            />
          )}
          <div className="flex flex-wrap items-end gap-4">
            <label className="flex flex-col gap-1 text-neutral-300">
              Automatisch
              <select
                value={options.interval_hours}
                onChange={(e) => setOptions({ ...options, interval_hours: Number(e.target.value) })}
                className="rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1.5"
              >
                {INTERVALS.some((i) => i.hours === options.interval_hours) || (
                  <option value={options.interval_hours}>alle {options.interval_hours} Stunden</option>
                )}
                {INTERVALS.map((i) => (
                  <option key={i.hours} value={i.hours}>
                    {i.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-neutral-300">
              Aufbewahren
              <span className="flex items-center gap-2">
                <input
                  type="number"
                  min={1}
                  max={1000}
                  value={options.keep}
                  onChange={(e) => setOptions({ ...options, keep: Math.max(1, Number(e.target.value)) })}
                  className="w-20 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1.5"
                />
                neueste
              </span>
            </label>
            <label
              className="flex items-center gap-2 pb-2 text-neutral-300"
              title="Die Bildanalysen der Duplikatsuche sind der größte Teil der Datenbank; ohne sie müsste nach einer Wiederherstellung neu gescannt werden."
            >
              <input
                type="checkbox"
                checked={options.embeddings}
                onChange={(e) => setOptions({ ...options, embeddings: e.target.checked })}
                className="size-4 accent-sky-500"
              />
              Bildanalysen einschließen
            </label>
            <button
              type="submit"
              disabled={!changed || saving}
              className="ml-auto rounded-md bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500 disabled:bg-neutral-700 disabled:text-neutral-400"
            >
              Speichern
            </button>
          </div>
          {!state.persisted && (
            <p className="text-xs text-amber-300">Ohne Config-Datei werden diese Einstellungen nicht dauerhaft gespeichert.</p>
          )}
          {error && <p className="rounded-md bg-red-950/60 px-3 py-2 text-red-200">{error}</p>}
        </form>

        <div className="flex items-center gap-3 border-t border-neutral-800 pt-4">
          <button
            type="button"
            onClick={onStart}
            disabled={running || changed}
            title={changed ? "Erst die Einstellungen speichern" : "Die Datenbank jetzt sichern"}
            className="rounded-md bg-emerald-700 px-3 py-1.5 font-medium text-white hover:bg-emerald-600 disabled:bg-neutral-700 disabled:text-neutral-400"
          >
            {running ? "Sicherung läuft …" : "Jetzt sichern"}
          </button>
          {job?.status === "failed" && (
            <span className="text-red-300" role="alert">
              Letzte Sicherung fehlgeschlagen: {job.error}
            </span>
          )}
          {job?.status === "done" && job.result && (
            <span className="text-emerald-300">
              Gesichert: {String(job.result.file).split("/").pop()} ({formatBytes(Number(job.result.size))})
            </span>
          )}
        </div>

        <section className="flex flex-col gap-1">
          <h3 className="text-xs font-semibold tracking-wider text-neutral-400 uppercase">
            Vorhandene Sicherungen ({state.backups.length})
          </h3>
          {state.backups.length === 0 ? (
            <p className="text-neutral-500">Noch keine Sicherung in diesem Ordner.</p>
          ) : (
            <ul className="max-h-48 overflow-y-auto font-mono text-xs">
              {state.backups.map((b) => (
                <li key={b.name} className="flex gap-3 py-0.5 text-neutral-300" title={b.restore_note}>
                  <span className="truncate">{b.name}</span>
                  <span
                    className={`ml-auto shrink-0 ${b.restorable ? "text-neutral-500" : "text-amber-300"}`}
                    aria-label="YAMM-Version"
                  >
                    {b.yamm_version ? `v${b.yamm_version}` : "–"}
                    {!b.restorable && " ⚠"}
                  </span>
                  <span
                    className={`shrink-0 ${b.verified === "restore" ? "text-emerald-400" : "text-neutral-500"}`}
                    title={
                      b.verified === "restore"
                        ? `Testweise wiederhergestellt ${b.verified_at ? dateTime(b.verified_at) : ""}`
                        : b.verified === "list"
                          ? "Beim Sichern gelesen – noch nicht testweise wiederhergestellt"
                          : "Nicht geprüft"
                    }
                    aria-label="Prüfstand"
                  >
                    {b.verified === "restore" ? "✓✓" : b.verified === "list" ? "✓" : "?"}
                  </span>
                  <button
                    type="button"
                    onClick={() => onVerify(b.name)}
                    disabled={verifying}
                    title="Testweise in eine Hilfsdatenbank einspielen (der Katalog bleibt unverändert)"
                    className="shrink-0 rounded border border-neutral-700 px-1.5 text-neutral-300 hover:bg-neutral-800 disabled:opacity-40"
                  >
                    Prüfen
                  </button>
                  <span className="shrink-0 text-neutral-500">{dateTime(b.created)}</span>
                  <span className="w-20 shrink-0 text-right text-neutral-500">{formatBytes(b.size)}</span>
                </li>
              ))}
            </ul>
          )}
          {verifying && <p className="text-xs text-sky-300">Testwiederherstellung läuft …</p>}
          {verifyJob?.status === "failed" && (
            <p className="text-xs text-red-300" role="alert">
              Testwiederherstellung fehlgeschlagen: {verifyJob.error}
            </p>
          )}
          {verifyJob?.status === "done" && verifyJob.result && (
            <p className="text-xs text-emerald-300">
              {String(verifyJob.result.file)} lässt sich einspielen ({String(verifyJob.result.images)} Bilder).
            </p>
          )}
          <p className="mt-1 text-xs text-neutral-500">
            ✓ = beim Sichern gelesen, ✓✓ = testweise wiederhergestellt. Wiederherstellen: Server stoppen, dann <code>uv run yamm-restore &lt;Datei&gt;</code> – vorher wird der aktuelle
            Stand automatisch gesichert. Ältere Sicherungen werden danach auf den aktuellen Stand migriert; ⚠
            markiert Sicherungen einer neueren YAMM-Version, die erst nach einem Update eingespielt werden können.
          </p>
        </section>

        <div className="flex justify-end">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Schließen
          </button>
        </div>
      </div>
    </div>
  );
}
