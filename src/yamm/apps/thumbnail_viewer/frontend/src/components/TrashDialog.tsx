import { formatBytes, formatCount } from "@yamm/ui";
import { useCallback, useEffect, useState } from "react";
import { trashApi } from "../api";
import type { TrashDay, TrashOptions, TrashState } from "../types";
import { confirmDialog } from "./Dialogs";

const POLL_MS = 1000;

/** "12 Dateien, 3,4 MB" */
function amount(days: TrashDay[]): string {
  const files = days.reduce((sum, d) => sum + d.files, 0);
  const size = days.reduce((sum, d) => sum + d.size, 0);
  return `${fileCount(files)}, ${formatBytes(size)}`;
}

const fileCount = (n: number) => `${formatCount(n)} ${n === 1 ? "Datei" : "Dateien"}`;

const since = (age: number) => (age <= 0 ? "heute" : age === 1 ? "seit gestern" : `seit ${formatCount(age)} Tagen`);

/**
 * The trash folder: its day folders, deleting old ones by themselves after some days
 * (off by default) and deleting old ones or everything now. Deleting is final.
 */
export function TrashDialog({ onClose }: { onClose: () => void }) {
  const [state, setState] = useState<TrashState | null>(null);
  const [options, setOptions] = useState<TrashOptions | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    trashApi
      .state()
      .then((next) => {
        setState(next);
        setOptions((current) => current ?? next.options);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(refresh, [refresh]);
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const job = state?.job ?? null;
  const running = job?.status === "queued" || job?.status === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setTimeout(refresh, POLL_MS);
    return () => clearTimeout(timer);
  }, [running, state, refresh]);

  async function save() {
    if (!options) return;
    setError(null);
    try {
      const next = await trashApi.saveOptions(options);
      setState(next);
      setOptions(next.options);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function remove(days: TrashDay[], what: string) {
    const ok = await confirmDialog(
      `${what} endgültig löschen?\n\n${amount(days)}. Das lässt sich nicht rückgängig machen.`,
      { title: "Papierkorb leeren", confirmLabel: "Endgültig löschen", danger: true },
    );
    if (!ok) return;
    setError(null);
    try {
      await trashApi.empty(days.map((d) => d.name));
      refresh();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const days = state?.days ?? [];
  const changed = options !== null && JSON.stringify(options) !== JSON.stringify(state?.options);
  const valid = options !== null && Number.isInteger(options.keep_days) && options.keep_days >= 1;
  const old = valid ? days.filter((d) => d.age > options.keep_days) : [];
  const blocked = running || !!state?.blocked;
  const problems = job?.status === "done" && Array.isArray(job.result?.errors) ? (job.result.errors as string[]) : [];
  const danger =
    "rounded-md border border-red-900 px-3 py-1.5 text-red-200 hover:bg-red-950 disabled:border-neutral-800 disabled:text-neutral-500 disabled:hover:bg-transparent";

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Papierkorb"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-xl flex-col gap-4 overflow-y-auto rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Papierkorb</h2>
        <p className="text-neutral-400">
          Gelöschte Dateien aller Kataloge, nach Tagen geordnet
          {state && (
            <>
              {" "}
              in <code className="break-all">{state.directory}</code>
            </>
          )}
          . Solange sie hier liegen, lassen sie sich von Hand zurückholen.
        </p>
        {state?.blocked && (
          <p className="rounded-md bg-amber-950/60 px-3 py-2 text-amber-200" role="alert">
            {state.blocked}: Hier wird nichts gelöscht.
          </p>
        )}

        {options && (
          <form
            className="flex flex-wrap items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void save();
            }}
          >
            <label className="flex items-center gap-2 text-neutral-300">
              <input
                type="checkbox"
                checked={options.auto}
                onChange={(e) => setOptions({ ...options, auto: e.target.checked })}
                className="size-4 accent-sky-500"
              />
              Automatisch endgültig löschen
            </label>
            <label className="flex items-center gap-2 text-neutral-300">
              nach
              <input
                type="number"
                min={1}
                max={3650}
                required
                value={options.keep_days || ""}
                onChange={(e) => setOptions({ ...options, keep_days: Number(e.target.value) })}
                className="w-20 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1.5"
                aria-label="Tage"
              />
              Tagen
            </label>
            <button
              type="submit"
              disabled={!changed || !valid}
              className="ml-auto rounded-md bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500 disabled:bg-neutral-700 disabled:text-neutral-400"
            >
              Speichern
            </button>
            {changed && options.auto && old.length > 0 && (
              <p className="w-full text-xs text-amber-300">
                Nach dem Speichern werden {amount(old)} innerhalb von 10 Minuten endgültig gelöscht.
              </p>
            )}
            {state && !state.persisted && (
              <p className="w-full text-xs text-amber-300">
                Ohne Config-Datei wird diese Einstellung nicht gespeichert und nichts automatisch gelöscht.
              </p>
            )}
          </form>
        )}
        {error && <p className="rounded-md bg-red-950/60 px-3 py-2 text-red-200">{error}</p>}

        <section className="flex flex-col gap-1 border-t border-neutral-800 pt-4">
          <h3 className="text-xs font-semibold tracking-wider text-neutral-400 uppercase">Inhalt</h3>
          {state === null ? (
            !error && <p className="text-neutral-500">Lädt …</p>
          ) : days.length === 0 ? (
            <p className="text-neutral-500">Der Papierkorb ist leer.</p>
          ) : (
            <>
              <p className="text-neutral-300">{amount(days)}</p>
              <ul className="max-h-48 overflow-y-auto font-mono text-xs" aria-label="Tage im Papierkorb">
                {days.map((d) => (
                  <li key={d.name} className={`flex gap-3 py-0.5 ${old.includes(d) ? "text-amber-300" : "text-neutral-300"}`}>
                    <span>{d.name}</span>
                    <span className="text-neutral-500">{since(d.age)}</span>
                    <span className="ml-auto text-neutral-500">{fileCount(d.files)}</span>
                    <span className="w-20 shrink-0 text-right text-neutral-500">{formatBytes(d.size)}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {running && <p className="text-xs text-sky-300">Papierkorb wird geleert …</p>}
          {job?.status === "failed" && (
            <p className="text-xs text-red-300" role="alert">
              Leeren fehlgeschlagen: {job.error}
            </p>
          )}
          {job?.status === "done" && job.result && (
            <p className="text-xs text-emerald-300" role="status">
              Zuletzt gelöscht: {fileCount(Number(job.result.files))}, {formatBytes(Number(job.result.freed))}
            </p>
          )}
          {problems.length > 0 && (
            <ul className="max-h-24 overflow-y-auto font-mono text-xs break-all text-red-300" role="alert">
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          )}
        </section>

        <div className="flex flex-wrap gap-2">
          {valid && (
            <button
              type="button"
              disabled={blocked || old.length === 0}
              onClick={() => void remove(old, `Alles, was älter als ${options.keep_days} Tage ist,`)}
              className={danger}
            >
              Älter als {formatCount(options.keep_days)} Tage löschen
              {old.length > 0 && ` (${amount(old)})`}
            </button>
          )}
          <button
            type="button"
            disabled={blocked || days.length === 0}
            onClick={() => void remove(days, "Den ganzen Papierkorb")}
            className={danger}
          >
            Ganz leeren
          </button>
          <button
            type="button"
            onClick={onClose}
            className="ml-auto rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800"
          >
            Schließen
          </button>
        </div>
      </div>
    </div>
  );
}
