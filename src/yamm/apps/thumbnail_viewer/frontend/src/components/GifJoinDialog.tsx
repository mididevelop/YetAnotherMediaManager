import { formatClock, formatCount } from "@yamm/ui";
import { useEffect, useRef, useState } from "react";
import { gifFrameUrl, gifJoinApi } from "../api";
import type { GifMergeJob, GifPiece, GifSeam } from "../types";

interface Props {
  /** the selected GIFs */
  ids: number[];
  /** The GIFs were joined (`job`) or the dialog closed without (`null`). */
  onClose: (job: GifMergeJob | null) => void;
}

const POLL_MS = 700;
const ACTIVE = new Set(["queued", "running"]);

/**
 * Join GIF snippets: the proposed order (from the first and last frames) can be changed
 * before the new GIF is made; the snippets stay as they are.
 */
export function GifJoinDialog({ ids, onClose }: Props) {
  const [pieces, setPieces] = useState<GifPiece[] | null>(null);
  const [seams, setSeams] = useState<GifSeam[]>([]);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<GifMergeJob | null>(null);
  const [busy, setBusy] = useState(false);
  const running = job !== null && ACTIVE.has(job.status);
  const runningRef = useRef(running);
  runningRef.current = running;

  async function propose() {
    setPieces(null);
    setError(null);
    try {
      const proposal = await gifJoinApi.propose(ids);
      setPieces(proposal.pieces);
      setSeams(proposal.seams);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    void propose();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && !runningRef.current) onClose(null);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (!job || !ACTIVE.has(job.status)) return;
    const timer = setTimeout(() => {
      gifJoinApi
        .job(job.id)
        .then(setJob)
        .catch((e: Error) => setError(e.message));
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job]);

  function move(index: number, by: -1 | 1) {
    setPieces((current) => {
      if (!current) return current;
      const next = [...current];
      [next[index], next[index + by]] = [next[index + by], next[index]];
      return next;
    });
  }

  async function start() {
    if (!pieces) return;
    setBusy(true);
    setError(null);
    try {
      setJob(await gifJoinApi.start(pieces.map((p) => p.id), name));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function cancel() {
    if (job) setJob(await gifJoinApi.cancel(job.id));
  }

  const seamOf = (a: GifPiece, b: GifPiece) => seams.find((s) => s.first_id === a.id && s.second_id === b.id);
  const totalMs = pieces?.reduce((sum, p) => sum + p.duration, 0) ?? 0;
  const totalFrames = pieces?.reduce((sum, p) => sum + p.frames, 0) ?? 0;
  const finished = job?.status === "done";

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-black/70 p-4"
      onClick={() => !running && onClose(finished ? job : null)}
      role="dialog"
      aria-modal="true"
      aria-label="GIFs zusammenführen"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-3xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">{ids.length} GIFs zusammenführen</h2>
        <p className="text-neutral-400">
          Die Reihenfolge ist vorgeschlagen: das letzte Bild eines GIFs wird mit dem ersten des nächsten verglichen.
          Prüfe sie und ändere sie mit ▲▼; die GIFs bleiben unverändert, es entsteht eine neue Datei.
        </p>

        {pieces === null && !error && <p className="text-neutral-400">Die Ränder der GIFs werden verglichen …</p>}
        {pieces && (
          <ol aria-label="Reihenfolge" className="flex min-h-0 flex-col overflow-y-auto">
            {pieces.map((piece, index) => {
              const next = pieces[index + 1];
              const seam = next ? seamOf(piece, next) : undefined;
              return (
                <li key={piece.id} className="flex flex-col">
                  <div className="flex items-center gap-3 rounded-md border border-neutral-800 bg-neutral-950 p-2">
                    <span className="w-5 text-right text-neutral-500">{index + 1}</span>
                    {(["first", "last"] as const).map((which) => (
                      <figure key={which} className="flex flex-col items-center gap-0.5">
                        <img
                          src={gifFrameUrl(piece.id, which)}
                          alt={`${which === "first" ? "Erstes" : "Letztes"} Bild von ${piece.filename}`}
                          loading="lazy"
                          className="h-36 w-48 rounded bg-black object-contain"
                        />
                        <figcaption className="text-[10px] text-neutral-500">
                          {which === "first" ? "erstes Bild" : "letztes Bild"}
                        </figcaption>
                      </figure>
                    ))}
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium text-neutral-100" title={piece.filename}>
                        {piece.filename}
                      </p>
                      <p className="text-xs text-neutral-500">
                        {piece.frames} Bilder · {formatClock(piece.duration / 1000)}
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={index === 0 || running}
                      onClick={() => move(index, -1)}
                      aria-label={`${piece.filename} nach oben`}
                      className="rounded border border-neutral-700 px-2 py-0.5 hover:bg-neutral-800 disabled:opacity-30"
                    >
                      ▲
                    </button>
                    <button
                      type="button"
                      disabled={index === pieces.length - 1 || running}
                      onClick={() => move(index, 1)}
                      aria-label={`${piece.filename} nach unten`}
                      className="rounded border border-neutral-700 px-2 py-0.5 hover:bg-neutral-800 disabled:opacity-30"
                    >
                      ▼
                    </button>
                  </div>
                  {next && (
                    <p
                      className={`py-0.5 pl-12 text-sm ${seam ? (seam.sure ? "text-emerald-300" : "text-amber-300") : "text-neutral-500"}`}
                      title={seam ? `Abstand ${formatCount(seam.cost)} (0 = nahtlos)` : undefined}
                    >
                      {seam ? (seam.sure ? "↓ passt gut" : "↓ unsicher") : "↓ von Hand sortiert"}
                    </p>
                  )}
                </li>
              );
            })}
          </ol>
        )}
        {pieces && (
          <p className="text-xs text-neutral-500">
            Ergebnis: {totalFrames} Bilder · {formatClock(totalMs / 1000)}
          </p>
        )}
        {pieces && !job && (
          <label className="flex items-center gap-2">
            <span className="text-neutral-300">Dateiname</span>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={`${pieces[0].filename.replace(/\.gif$/i, "")}_merged`}
              aria-label="Dateiname"
              className="min-w-0 flex-1 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 outline-none focus:border-sky-500"
            />
            <span className="text-neutral-500">.gif</span>
          </label>
        )}

        {job && (
          <div className="flex flex-col gap-1.5">
            <div
              role="progressbar"
              aria-valuenow={Math.round(job.progress * 100)}
              aria-valuemin={0}
              aria-valuemax={100}
              className="h-2 overflow-hidden rounded bg-neutral-800"
            >
              <div className="h-full bg-sky-500 transition-all" style={{ width: `${Math.round(job.progress * 100)}%` }} />
            </div>
            <p className="text-neutral-300">
              {job.status === "queued" && "Wartet …"}
              {job.status === "running" && `Wird geschrieben … ${Math.round(job.progress * 100)} %`}
              {finished && `Fertig: ${job.filename} wurde im Katalog angelegt.`}
              {job.status === "cancelled" && "Abgebrochen."}
              {job.status === "failed" && `Fehlgeschlagen: ${job.error ?? "unbekannter Fehler"}`}
            </p>
          </div>
        )}
        {error && (
          <p role="alert" className="text-red-300">
            {error}
          </p>
        )}

        <div className="flex justify-end gap-2 pt-1">
          {running ? (
            <button
              type="button"
              onClick={() => void cancel()}
              className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800"
            >
              Abbrechen
            </button>
          ) : (
            <button
              type="button"
              onClick={() => onClose(finished ? job : null)}
              className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800"
            >
              {finished ? "Schließen" : "Abbrechen"}
            </button>
          )}
          {!job && (
            <>
              <button
                type="button"
                onClick={() => void propose()}
                disabled={busy}
                className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800 disabled:opacity-50"
              >
                Neu vorschlagen
              </button>
              <button
                type="button"
                onClick={() => void start()}
                disabled={busy || !pieces}
                className="rounded-lg bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500 disabled:bg-neutral-800 disabled:text-neutral-500"
              >
                Zusammenführen
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
