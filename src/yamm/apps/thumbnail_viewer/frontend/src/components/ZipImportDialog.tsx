import { useEffect, useRef, useState } from "react";
import { exchangeApi, jobsApi } from "../api";
import { useJob } from "../hooks/useJob";
import type { CatalogJob, ExchangeUpload } from "../types";

const fmt = (v: unknown) => Number(v ?? 0).toLocaleString("de-DE");
const megabytes = (v: unknown) => `${(Number(v ?? 0) / 2 ** 20).toLocaleString("de-DE", { maximumFractionDigits: 1 })} MB`;
const baseName = (path: string) => path.split("/").filter(Boolean).pop() ?? path;
const stem = (name: string) => name.replace(/\.zip$/i, "").replace(/[/\\]/g, "_");

/** What the import job is doing (`progress.phase`). */
function phaseText(progress: CatalogJob["progress"]): string {
  const p = progress ?? {};
  switch (p.phase) {
    case "unpack":
      return `Entpacke … ${fmt(p.done)}/${fmt(p.total)} Dateien`;
    case "import":
      return "Nehme in den Katalog auf …";
    case "metadata":
      return "Übernehme Tags und Bewertungen …";
    default:
      return "Lese das Archiv …";
  }
}

interface Props {
  /** the folder of the folder view: the archive is unpacked into it */
  folder: string;
  /** the import job finished (the folder view reloads) */
  onDone: (job: CatalogJob) => void;
  onClose: () => void;
}

/**
 * Upload an exchange zip of another YAMM installation and unpack it into `folder` (or a
 * new sub-folder of it); its images come into the catalog with their tags, ratings and
 * texts (`specs/austausch.md`).
 */
export function ZipImportDialog({ folder, onDone, onClose }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [sent, setSent] = useState<number | null>(null);
  const [upload, setUpload] = useState<ExchangeUpload | null>(null);
  const [ownFolder, setOwnFolder] = useState(true);
  const [subfolder, setSubfolder] = useState("");
  const [uploadError, setUploadError] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const startedHere = useRef<string | null>(null);
  const { job, error, start } = useJob("zip-import", (finished) => {
    if (finished.id === startedHere.current) onDone(finished);
  });
  const own = job !== null && job.id === startedHere.current ? job : null;
  const running = own !== null && (own.status === "queued" || own.status === "running");
  const uploading = sent !== null && upload === null && uploadError === null;
  const result = own?.status === "done" ? own.result : null;
  const busy = running || uploading;
  const busyRef = useRef(busy);
  busyRef.current = busy;

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && !busyRef.current) onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => () => abort.current?.abort(), []);

  function send(chosen: File) {
    setFile(chosen);
    setUpload(null);
    setUploadError(null);
    setSubfolder(stem(chosen.name));
    setSent(0);
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    exchangeApi
      .upload(chosen, setSent, controller.signal)
      .then(setUpload)
      .catch((e: Error) => {
        if (e.name === "AbortError") setSent(null);
        else setUploadError(e.message);
      });
  }

  function run() {
    if (!upload) return;
    const into = ownFolder ? subfolder.trim() || stem(upload.name) : null;
    start(async () => {
      const started = await exchangeApi.importZip(upload.upload, folder, into);
      startedHere.current = started.id;
      return started;
    });
  }

  const input = "rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 outline-none focus:border-sky-500";
  const target = ownFolder ? `${baseName(folder)}/${subfolder.trim() || "…"}` : baseName(folder);
  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={busy ? undefined : onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Zip importieren"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex w-full max-w-lg flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">📦 Zip importieren</h2>
        <p className="text-neutral-400">
          Ein Zip, das YAMM mit „📦 Als Zip mit Dateien …“ exportiert hat, wird hier entpackt und in den Katalog
          aufgenommen, mit Tags, Bewertung, Farblabels und Texten. Vorhandene Dateien werden nie überschrieben: dieselbe
          Datei wird weiterbenutzt, bei einer anderen bekommt das Bild einen freien Namen (<span className="font-mono">a-001.jpg</span>).
        </p>
        <input
          type="file"
          accept=".zip,application/zip"
          disabled={busy || own !== null}
          aria-label="Zip-Datei"
          onChange={(e) => {
            const chosen = e.target.files?.[0];
            if (chosen) send(chosen);
          }}
          className="text-xs text-neutral-300 file:mr-3 file:rounded-md file:border file:border-neutral-700 file:bg-neutral-800 file:px-3 file:py-1.5 file:text-neutral-100"
        />
        {uploading && file && (
          <div className="flex flex-col gap-1 text-xs text-sky-300" role="status">
            <span>
              Lade hoch … {Math.round((sent ?? 0) * 100)} % von {megabytes(file.size)}
            </span>
            <progress value={sent ?? 0} max={1} className="h-1.5 w-full" />
          </div>
        )}
        {uploadError && <p className="text-xs text-red-300">{uploadError}</p>}
        {upload && (
          <div className="flex flex-col gap-2 rounded-md border border-neutral-800 p-3 text-xs">
            <p className="text-neutral-200">
              {fmt(upload.images)} Bilder, {megabytes(upload.bytes)}
              {upload.catalog && <> aus dem Katalog „{upload.catalog}“</>}
              {upload.exported_at && <>, exportiert {new Date(upload.exported_at).toLocaleString("de-DE")}</>}
              {upload.yamm_version && <> (YAMM {upload.yamm_version})</>}
            </p>
            <label className="flex items-center gap-2 text-neutral-300">
              <input
                type="checkbox"
                checked={ownFolder}
                disabled={running || own !== null}
                onChange={(e) => setOwnFolder(e.target.checked)}
                className="size-3.5 accent-sky-500"
              />
              In eigenen Unterordner
              {ownFolder && (
                <input
                  value={subfolder}
                  disabled={running || own !== null}
                  onChange={(e) => setSubfolder(e.target.value)}
                  aria-label="Name des Unterordners"
                  className={`${input} flex-1 text-xs`}
                />
              )}
            </label>
            <p className="text-neutral-500">
              Ziel: <span className="font-mono text-neutral-300">{target}</span>
            </p>
          </div>
        )}
        {own?.status === "queued" && <p className="text-xs text-amber-300/80">Wartet, bis die laufende Aufgabe fertig ist …</p>}
        {own?.status === "running" && (
          <p className="text-xs text-sky-300" role="status">
            {phaseText(own.progress)}
          </p>
        )}
        {result && (
          <p className="text-xs text-neutral-300" role="status">
            Fertig: {fmt(result.imported)} neue Bilder
            {Number(result.merged) > 0 && `, ${fmt(result.merged)} schon im Katalog ergänzt`}
            {Number(result.renamed) > 0 && `, ${fmt(result.renamed)} umbenannt`}
            {Number(result.reused_files) > 0 && `, ${fmt(result.reused_files)} Dateien waren schon da`}.
            {Array.isArray(result.errors) && result.errors.length > 0 && (
              <span className="block text-amber-300">{result.errors.join(" · ")}</span>
            )}
          </p>
        )}
        {(error ?? (own?.status === "failed" ? own.error : null)) && (
          <p className="text-xs text-red-300">{error ?? own?.error}</p>
        )}
        <div className="flex justify-end gap-2">
          {uploading && (
            <button
              type="button"
              onClick={() => abort.current?.abort()}
              className="rounded-md border border-red-900 px-3 py-1.5 text-red-200 hover:bg-red-950"
            >
              Hochladen abbrechen
            </button>
          )}
          {running && own && (
            <button
              type="button"
              onClick={() => void jobsApi.cancel(own.id)}
              title="Beim Entpacken wird alles schon Geschriebene wieder entfernt; danach bleibt, was aufgenommen ist"
              className="rounded-md border border-red-900 px-3 py-1.5 text-red-200 hover:bg-red-950"
            >
              Abbrechen
            </button>
          )}
          {!busy && (
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-neutral-700 px-3 py-1.5 text-neutral-200 hover:bg-neutral-800"
            >
              Schließen
            </button>
          )}
          {!result && (
            <button
              type="button"
              onClick={run}
              disabled={!upload || running || (ownFolder && !subfolder.trim())}
              className="rounded-md bg-sky-700 px-3 py-1.5 font-medium text-white hover:bg-sky-600 disabled:bg-neutral-700"
            >
              Importieren
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
