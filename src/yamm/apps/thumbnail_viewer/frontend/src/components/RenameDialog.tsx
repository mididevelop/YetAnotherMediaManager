import { formatCount } from "@yamm/ui";
import { useCallback, useEffect, useState } from "react";
import { catalogThumbnailUrl, renameApi } from "../api";
import { jobActive, useJob } from "../hooks/useJob";
import type { CatalogJob, RenameOnly, RenamePreview, RenameRequest, RenameRow } from "../types";
import { baseName } from "../paths";

const stemOf = (name: string) => (name.includes(".") ? name.slice(0, name.lastIndexOf(".")) : name);
const PAGE = 300;

/** Why a name changed, as a short mark (spec: umbenennen § 6). */
export const REASONS: Record<string, string> = {
  form: "Form",
  hash: "Hash",
  post_id: "Post-ID",
  artist: "Artist",
  filler: "Füllwort",
  copy: "Kopie (n)",
  cut: "gekürzt",
  tags: "aus Tags",
  folder: "aus Ordner",
  number: "Nr.",
  part: "Serienteil",
  manual: "von Hand",
};

const PROBLEMS: Record<string, string> = {
  missing: "Datei fehlt",
  taken: "Name schon vergeben",
  invalid: "Name ungültig",
  same_suffix: "gleiche Endung doppelt",
};

const FILTERS: [RenameOnly, string][] = [
  ["changes", "Änderungen"],
  ["numbered", "nummeriert"],
  ["tags", "aus Tags"],
  ["problems", "Probleme"],
  ["all", "alle"],
];

/** What to rename: a folder (with or without sub-folders) or catalog images. */
export type RenameTarget = { dir: string } | { imageIds: number[] };

interface Props {
  target: RenameTarget;
  onStart: (body: RenameRequest) => void;
  onClose: () => void;
}

/**
 * Rename catalog files to one scheme of names: lower case, `_` between words, without
 * hashes, post ids and the artist of the folder, `-001` where several would be called
 * the same. The server's preview shows each old and new name; rows can be left out and
 * names given by hand before anything changes.
 */
export function RenameDialog({ target, onStart, onClose }: Props) {
  const [recursive, setRecursive] = useState(false);
  const [dropPostIds, setDropPostIds] = useState(true);
  const [dropHashes, setDropHashes] = useState(true);
  const [overrides, setOverrides] = useState<Record<number, string>>({});
  const [exclude, setExclude] = useState<Set<number>>(new Set());
  const [only, setOnly] = useState<RenameOnly>("changes");
  const [shown, setShown] = useState<{ key: string; preview: RenamePreview } | null>(null);
  const [more, setMore] = useState<RenameRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<number | null>(null);

  const body: RenameRequest = {
    ...("dir" in target ? { dir: target.dir, recursive } : { image_ids: target.imageIds }),
    drop_post_ids: dropPostIds,
    drop_hashes: dropHashes,
    overrides,
    exclude: [...exclude],
  };

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && editing === null) onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, editing]);

  const key = JSON.stringify({ body, only });
  useEffect(() => {
    let cancelled = false;
    setError(null);
    const timer = setTimeout(() => {
      const { body: wanted, only: which } = JSON.parse(key) as { body: RenameRequest; only: RenameOnly };
      renameApi
        .preview(wanted, which, 0, PAGE)
        .then((p) => {
          if (cancelled) return;
          setShown({ key, preview: p });
          setMore([]);
        })
        .catch((e: Error) => !cancelled && setError(e.message));
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [key]);

  const preview = shown?.preview ?? null;
  const stale = shown?.key !== key;
  const rows = preview ? [...preview.rows, ...more] : [];
  const counts = preview?.counts;

  function loadMore() {
    if (!preview) return;
    renameApi
      .preview(body, only, rows.length, PAGE)
      .then((p) => setMore((m) => [...m, ...p.rows]))
      .catch((e: Error) => setError(e.message));
  }

  function toggle(id: number) {
    setExclude((old) => {
      const next = new Set(old);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function give(row: RenameRow, stem: string) {
    setEditing(null);
    const wanted = stem.trim();
    setOverrides((old) => {
      const next = { ...old };
      if (!wanted || wanted === stemOf(row.new)) {
        if (!wanted) delete next[row.image_id];
        return next;
      }
      next[row.image_id] = wanted;
      return next;
    });
  }

  const what = "dir" in target ? baseName(target.dir) : `${formatCount(target.imageIds.length)} ausgewählte Bilder`;
  const check = "size-4 accent-sky-500";
  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Dateinamen vereinheitlichen"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-5xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Dateinamen vereinheitlichen</h2>
        <p className="text-neutral-400">
          <span className="font-mono text-neutral-300">{what}</span>: klein, Wörter mit <code>_</code>, ohne Hashes,
          Post-IDs, Füllwörter am Ende und den Artist des Ordners. Heißen danach mehrere Dateien eines Ordners
          gleich, bekommen sie <code>-001</code>, <code>-002</code> … in der alten Reihenfolge. Begleitdateien
          (XMP, Prompt) und gleichnamige Varianten ziehen mit; der alte Name bleibt im Katalog suchbar.
        </p>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-neutral-300">
          {"dir" in target && (
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={recursive} onChange={(e) => setRecursive(e.target.checked)} className={check} />
              mit Unterordnern
            </label>
          )}
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={dropPostIds} onChange={(e) => setDropPostIds(e.target.checked)} className={check} />
            Post-IDs entfernen
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={dropHashes} onChange={(e) => setDropHashes(e.target.checked)} className={check} />
            Hashes entfernen
          </label>
          <span className="ml-auto flex items-center gap-1" role="group" aria-label="Zeilen">
            {FILTERS.map(([value, label]) => (
              <button
                key={value}
                type="button"
                onClick={() => setOnly(value)}
                aria-pressed={only === value}
                className={`rounded-md px-2 py-0.5 text-xs ${only === value ? "bg-sky-800 text-white" : "text-neutral-400 hover:bg-neutral-800"}`}
              >
                {label}
              </button>
            ))}
          </span>
        </div>
        <div className="min-h-[12rem] flex-1 overflow-y-auto rounded-md border border-neutral-800">
          {!preview && !error && <p className="p-3 text-xs text-neutral-500">prüfe …</p>}
          {preview && rows.length === 0 && <p className="p-3 text-xs text-neutral-500">Keine Zeilen.</p>}
          {preview && rows.length > 0 && (
            <table className={`w-full text-xs ${stale ? "opacity-50" : ""}`} aria-label="Vorschau" aria-busy={stale}>
              <tbody>
                {rows.map((row, index) => {
                  const folderChanged = index === 0 || rows[index - 1].folder !== row.folder;
                  const off = row.excluded || row.problem !== null;
                  return [
                    folderChanged && (
                      <tr key={`f${row.folder}`} className="bg-neutral-950/60">
                        <td colSpan={5} className="px-3 py-1 font-mono text-neutral-500">
                          {row.folder}
                        </td>
                      </tr>
                    ),
                    <tr key={row.image_id} className="border-b border-neutral-800 last:border-0">
                      <td className="w-6 px-2 py-0.5">
                        <input
                          type="checkbox"
                          checked={!row.excluded}
                          disabled={row.problem !== null}
                          onChange={() => toggle(row.image_id)}
                          aria-label={`${row.old} umbenennen`}
                          className={check}
                        />
                      </td>
                      <td className="w-10 py-0.5">
                        <img src={catalogThumbnailUrl(row.image_id, 256, row.old)} alt="" loading="lazy" className="h-8 w-8 rounded object-cover" />
                      </td>
                      <td className="max-w-[18rem] truncate px-2 py-0.5 font-mono text-neutral-400" title={row.old}>
                        {row.old}
                      </td>
                      <td className={`max-w-[22rem] px-2 py-0.5 font-mono ${off ? "text-neutral-500" : row.new === row.old ? "text-neutral-500" : "text-neutral-100"}`}>
                        {editing === row.image_id ? (
                          <input
                            autoFocus
                            defaultValue={overrides[row.image_id] ?? stemOf(row.new)}
                            aria-label="Neuer Name"
                            onBlur={(e) => give(row, e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") give(row, e.currentTarget.value);
                              if (e.key === "Escape") setEditing(null);
                            }}
                            className="w-full rounded border border-sky-600 bg-neutral-950 px-1 outline-none"
                          />
                        ) : (
                          <button
                            type="button"
                            disabled={off}
                            onClick={() => setEditing(row.image_id)}
                            title="Namen von Hand ändern"
                            className="max-w-full truncate text-left hover:text-sky-300 disabled:hover:text-inherit"
                          >
                            {row.new}
                          </button>
                        )}
                      </td>
                      <td className="px-2 py-0.5">
                        {row.problem ? (
                          <span className="text-red-300">{PROBLEMS[row.problem] ?? row.problem}</span>
                        ) : row.excluded ? (
                          <span className="text-neutral-500">ausgenommen</span>
                        ) : (
                          <span className="flex flex-wrap gap-1">
                            {row.reasons.map((reason) => (
                              <span key={reason} className="rounded bg-neutral-800 px-1.5 text-[11px] text-neutral-300">
                                {REASONS[reason] ?? reason}
                              </span>
                            ))}
                          </span>
                        )}
                      </td>
                    </tr>,
                  ];
                })}
              </tbody>
            </table>
          )}
          {preview && rows.length < preview.total && (
            <button type="button" onClick={loadMore} className="m-2 rounded-md border border-neutral-700 px-3 py-1 text-xs hover:bg-neutral-800">
              Weitere laden ({formatCount(preview.total - rows.length)})
            </button>
          )}
        </div>
        <div className="text-xs" role="status">
          {error && <p className="text-red-300">{error}</p>}
          {!error && counts && !stale && (
            <p className="text-neutral-300">
              {formatCount(counts.images)} Bilder: {formatCount(counts.changes)} werden umbenannt ({formatCount(counts.files)} Dateien mit
              Begleitdateien, {formatCount(counts.folders)} Ordner) · {formatCount(counts.unchanged)} bleiben
              {counts.numbered > 0 && ` · ${formatCount(counts.numbered)} nummeriert`}
              {counts.tags > 0 && ` · ${formatCount(counts.tags)} aus Tags`}
              {counts.excluded > 0 && ` · ${formatCount(counts.excluded)} ausgenommen`}
              {counts.problems > 0 && <span className="text-red-300"> · {formatCount(counts.problems)} Probleme</span>}
            </p>
          )}
        </div>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Abbrechen
          </button>
          <button
            type="button"
            onClick={() => onStart(body)}
            disabled={!counts || stale || error !== null || counts.changes === 0}
            className="rounded-md bg-sky-700 px-3 py-1.5 font-medium text-white hover:bg-sky-600 disabled:bg-neutral-700"
          >
            Umbenennen{counts && counts.changes > 0 ? ` (${formatCount(counts.changes)})` : ""}
          </button>
        </div>
      </div>
    </div>
  );
}

interface SelectionProps {
  imageIds: number[];
  /** the job finished: these images may show other names now */
  onRenamed: (ids: number[]) => void;
  onClose: () => void;
}

/** {@link RenameDialog} for selected catalog images, then the job's progress and result. */
export function RenameSelection({ imageIds, onRenamed, onClose }: SelectionProps) {
  const [started, setStarted] = useState(false);
  const onDone = useCallback(
    (job: CatalogJob) => {
      if (job.status === "done") onRenamed(imageIds);
    },
    [onRenamed, imageIds],
  );
  const rename = useJob("file-rename", onDone);
  const job = started ? rename.job : null;

  if (!started) {
    return (
      <RenameDialog
        target={{ imageIds }}
        onStart={(body) => {
          setStarted(true);
          rename.start(() => renameApi.start(body));
        }}
        onClose={onClose}
      />
    );
  }
  const result = job?.status === "done" ? job.result : null;
  const failed = result && Array.isArray(result.failed) ? (result.failed as string[]) : [];
  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Dateinamen vereinheitlichen"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex w-full max-w-md flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Dateinamen vereinheitlichen</h2>
        <p role="status" className="text-neutral-300">
          {rename.error && <span className="text-red-300">{rename.error}</span>}
          {!rename.error && (!job || jobActive(job)) && (
            <span className="text-sky-300">
              Benenne um … {formatCount(Number(job?.progress?.done ?? 0))}/{formatCount(Number(job?.progress?.total ?? 0))} Ordner
            </span>
          )}
          {result && (
            <>
              {formatCount(Number(result.images))} Bilder umbenannt ({formatCount(Number(result.files))} Dateien mit Begleitdateien).
              {failed.length > 0 && <span className="block text-red-300">{formatCount(failed.length)} Ordner zurückbenannt: {failed.join("; ")}</span>}
              <span className="block text-xs text-neutral-500">Zurücknehmen unter ⚙ → Verlauf → Umbenennungen.</span>
            </>
          )}
        </p>
        <div className="flex justify-end">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Schließen
          </button>
        </div>
      </div>
    </div>
  );
}
