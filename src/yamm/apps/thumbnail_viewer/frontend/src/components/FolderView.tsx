import { fileItems, formatBytes, formatCount, formatDimensions, hiddenBy, isPdfName, isVideoName, Lightbox, mediaApi, parentDir, thumbnailUrl, type FileInfo } from "@yamm/ui";
import { useCallback, useContext, useEffect, useRef, useState, type MouseEvent } from "react";
import { filesApi, renameApi } from "../api";
import { ActiveCatalog, useFeature, useFolderSplit, useVariantFolder } from "../catalog";
import { gridColumns } from "../grid";
import { useJob } from "../hooks/useJob";
import type { CatalogJob, MoveTarget, RenameRequest, SplitRequest } from "../types";
import { promptDialog } from "./Dialogs";
import { ExifOverlay } from "./ExifOverlay";
import { FolderDelete } from "./FolderDelete";
import { FilesMenu, type FolderCommand, FolderMenu } from "./folderView/FolderMenus";
import { FolderRemove } from "./FolderRemove";
import { FolderSeries } from "./FolderSeries";
import { FolderImport } from "./ImportControls";
import { MoveDialog } from "./MoveDialog";
import { OrientationSign } from "./OrientationSign";
import { RenameDialog } from "./RenameDialog";
import { SplitDialog } from "./SplitDialog";
import { ZipImportDialog } from "./ZipImportDialog";
import { ORIENTATION_LABELS, orientationOf } from "../orientation";
import { baseName } from "../paths";


/** Where `path` is after the move of a finished `file-move` job (unchanged if not moved). */
function movedPath(path: string, params: CatalogJob["params"]): string {
  const sources = (params.sources as string[] | undefined) ?? [];
  for (const source of sources) {
    if (path !== source && !path.startsWith(`${source}/`)) continue;
    const to =
      typeof params.name === "string"
        ? `${parentDir(source)}/${params.name.trim()}`
        : `${params.target as string}/${baseName(source)}`;
    return to + path.slice(source.length);
  }
  return path;
}

interface Props {
  folder: string | null;
  /** catalog images directly in `folder` */
  inCatalog: number;
  tileSize: number;
  onImported: (job: CatalogJob) => void;
  /** folders or files changed: show `folder` (where the shown one went, or a new one) */
  onChanged: (folder: string) => void;
  /** show a folder hidden in this catalog again (absent: the catalogs cannot be changed) */
  onUnhide?: (hidden: string) => void;
  /** the folder's catalog images became a series: reload the catalog */
  onSeriesMade?: () => void;
  /** a folder was deleted with everything in it */
  onFolderDeleted?: (folder: string, gone: boolean) => void;
  /** a folder's catalog images left the catalog (files untouched) */
  onFolderRemoved?: (folder: string) => void;
  /** Open the folder menu at a point once `path` is shown (right click in the tree; a new object each time). */
  menuRequest?: { path: string; x: number; y: number } | null;
  /** Run a command of the folder menu once `path` is shown (from the catalog's tree; a new object each time). */
  commandRequest?: { path: string; command: FolderCommand } | null;
}

/**
 * File system view of one folder (shared media API) with a small file manager: new
 * folder, rename or move the folder, move selected images (with their sidecars). The
 * catalog follows every change. Editing, upscaling and the other catalog features need
 * the folder in the catalog ("In Katalog aufnehmen").
 */
export function FolderView({
  folder,
  inCatalog,
  tileSize,
  onImported,
  onChanged,
  onUnhide,
  onSeriesMade,
  onFolderDeleted,
  onFolderRemoved,
  menuRequest = null,
  commandRequest = null,
}: Props) {
  const [images, setImages] = useState<FileInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lightbox, setLightbox] = useState<number | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [moving, setMoving] = useState<string[] | null>(null);
  const [roots, setRoots] = useState<string[]>([]);
  const [reloadKey, setReloadKey] = useState(0);
  // the folder holds numbered folders (NN_name): it can be split
  const [numbered, setNumbered] = useState(false);
  const [splitting, setSplitting] = useState(false);
  const [zipImport, setZipImport] = useState(false);
  // the tile under the mouse shows the file's EXIF data
  const [hovered, setHovered] = useState<string | null>(null);
  // the context menu of the folder or of the selected files (spec: kontextmenue)
  const [menu, setMenu] = useState<{ of: "folder" | "files"; x: number; y: number } | null>(null);
  const closeMenu = useCallback(() => setMenu(null), []);
  // a button of the folder pressed from the menu (`n` counts up: every press runs)
  const [request, setRequest] = useState<{ command: FolderCommand | null; n: number }>({ command: null, n: 0 });
  const requested = (command: FolderCommand) => (request.command === command ? request.n : 0);

  const onMoveDone = useCallback(
    (job: CatalogJob) => {
      setSelected(new Set());
      setReloadKey((k) => k + 1);
      if (job.status === "done" && folder) onChanged(movedPath(folder, job.params));
    },
    [folder, onChanged],
  );
  const move = useJob("file-move", onMoveDone);
  const onSplitDone = useCallback(
    (job: CatalogJob) => {
      setReloadKey((k) => k + 1);
      if (job.status === "done" && folder) onChanged(folder);
    },
    [folder, onChanged],
  );
  const split = useJob("folder-split", onSplitDone);
  const [renaming, setRenaming] = useState(false);
  const renameFiles = useJob("file-rename", onSplitDone);
  const canSplit = useFolderSplit();
  const orientations = useFeature("orientation");
  const hiddenDirs = useContext(ActiveCatalog)?.hidden_dirs;
  const variants = useVariantFolder(folder ?? "");

  useEffect(() => {
    mediaApi
      .roots()
      .then((entries) => setRoots(entries.map((e) => e.path)))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!folder) return;
    let cancelled = false;
    setImages(null);
    setError(null);
    setLightbox(null);
    mediaApi
      .images(folder)
      .then((files) => !cancelled && setImages(files))
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [folder, reloadKey]);

  useEffect(() => {
    if (!folder) return;
    let cancelled = false;
    setNumbered(false);
    mediaApi
      .dirs(folder)
      .then((dirs) => !cancelled && setNumbered(dirs.some((d) => /^\d+_./.test(d.name))))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [folder, reloadKey]);

  useEffect(() => setSelected(new Set()), [folder]);

  // right click on a folder of the tree: its menu once it is the one shown
  useEffect(() => {
    if (menuRequest && menuRequest.path === folder) setMenu({ of: "folder", x: menuRequest.x, y: menuRequest.y });
  }, [menuRequest, folder]);

  // a command from the catalog's folder tree runs once its folder is shown
  const runCommand = useRef<(which: FolderCommand) => void>(() => undefined);
  const ranRequest = useRef<object | null>(null);
  useEffect(() => {
    if (!commandRequest || commandRequest.path !== folder || ranRequest.current === commandRequest) return;
    ranRequest.current = commandRequest;
    runCommand.current(commandRequest.command);
  }, [commandRequest, folder]);

  if (!folder) return <p className="py-16 text-center text-neutral-500">← Links einen Ordner auswählen.</p>;
  const current = folder;
  const totalBytes = images?.reduce((sum, f) => sum + f.size, 0) ?? 0;
  const isRoot = roots.includes(current);
  const hiddenUnder = hiddenBy(current, hiddenDirs);
  const busy = move.running || split.running || renameFiles.running;

  function startRename(body: RenameRequest) {
    setRenaming(false);
    renameFiles.start(() => renameApi.start(body));
  }

  function startSplit(body: SplitRequest) {
    setSplitting(false);
    split.start(() => filesApi.split(body));
  }

  function start(sources: string[], to: MoveTarget) {
    setMoving(null);
    move.start(() => filesApi.move(sources, to));
  }

  async function newFolder() {
    const name = await promptDialog(`Neuer Ordner in\n${current}`, { title: "Neuer Ordner", confirmLabel: "Anlegen" });
    if (!name) return;
    try {
      const created = await filesApi.createFolder(current, name);
      onChanged(created.path);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function rename() {
    const name = await promptDialog(
      `Ordner umbenennen:\n${current}\n\nDie Katalogbilder darin behalten Tags, Bewertungen und Prompts.`,
      { title: "Umbenennen", confirmLabel: "Umbenennen", defaultValue: baseName(current) },
    );
    if (name && name !== baseName(current)) start([current], { name });
  }

  function command(which: FolderCommand) {
    if (which === "new") void newFolder();
    else if (which === "rename") void rename();
    else if (which === "move") setMoving([current]);
    else setRequest((r) => ({ command: which, n: r.n + 1 }));
  }
  runCommand.current = command;

  /** Right click on a file: the menu of the selection (a file outside it is selected alone first). */
  function fileMenu(event: MouseEvent, path: string) {
    if (event.shiftKey) return;
    event.preventDefault();
    if (!selected.has(path)) setSelected(new Set([path]));
    setMenu({ of: "files", x: event.clientX, y: event.clientY });
  }

  /** Right click on the free space of the view: the menu of the folder. */
  function folderMenu(event: MouseEvent<HTMLDivElement>) {
    const target = event.target as HTMLElement;
    // a file handled it; dialogs (portals) and fields keep the browser's menu
    if (event.defaultPrevented || event.shiftKey || !event.currentTarget.contains(target)) return;
    if (target.closest("input, textarea, select")) return;
    event.preventDefault();
    setMenu({ of: "folder", x: event.clientX, y: event.clientY });
  }

  function toggle(path: string) {
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  }

  function clickTile(event: MouseEvent, path: string, index: number) {
    if (event.ctrlKey || event.metaKey || selected.size > 0) toggle(path);
    else setLightbox(index);
  }

  const action =
    "rounded-md border border-neutral-700 px-2.5 py-1 text-xs text-neutral-300 hover:border-neutral-500 disabled:opacity-50";
  const progress = move.job?.progress;
  const chosenNames = images?.filter((f) => selected.has(f.path)).map((f) => f.name) ?? [];
  return (
    <div onContextMenu={folderMenu}>
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="min-w-0 truncate text-sm text-neutral-400" title={current}>
          <span className="font-mono">{current}</span>
          {images && ` · ${images.length} Bilder · ${formatBytes(totalBytes)}`}
        </p>
        {inCatalog > 0 && (
          <span
            className={`shrink-0 rounded px-2 py-0.5 text-xs ${
              images && inCatalog < images.length
                ? "bg-amber-900/50 text-amber-300"
                : "bg-emerald-900/60 text-emerald-300"
            }`}
          >
            {images && inCatalog < images.length
              ? `${formatCount(inCatalog)} von ${formatCount(images.length)} im Katalog`
              : "✓ Im Katalog"}
          </span>
        )}
        {hiddenUnder && (
          <span
            className="flex shrink-0 items-center gap-2 rounded bg-neutral-800 px-2 py-0.5 text-xs text-neutral-300"
            title={hiddenUnder}
          >
            ⊘ In diesem Katalog ausgeblendet{hiddenUnder !== current && ` (über ${baseName(hiddenUnder)})`}
            {onUnhide && (
              <button type="button" onClick={() => onUnhide(hiddenUnder)} className="text-sky-300 hover:underline">
                Einblenden
              </button>
            )}
          </span>
        )}
        {variants.entry && (
          <span
            className="flex shrink-0 items-center gap-2 rounded bg-teal-950/60 px-2 py-0.5 text-xs text-teal-200"
            title={`${variants.entry}: der Duplikat-Scan vergleicht die Bilder darin nicht untereinander`}
          >
            ≠ Varianten-Ordner{variants.entry !== current && ` (über ${baseName(variants.entry)})`}
            {variants.set && (
              <button
                type="button"
                onClick={() => variants.set?.(variants.entry ?? current, false)}
                className="text-sky-300 hover:underline"
              >
                Aufheben
              </button>
            )}
          </span>
        )}
        <span className="ml-auto flex items-center gap-3">
          <FolderImport folder={current} onImported={onImported} request={requested("import")} />
        </span>
      </div>
      <div className="mb-3 flex flex-wrap items-center gap-2" aria-label="Dateien verwalten">
        <button type="button" onClick={() => void newFolder()} disabled={busy} className={action}>
          + Neuer Ordner
        </button>
        <button
          type="button"
          onClick={() => setZipImport(true)}
          disabled={busy}
          title="Ein Zip einer anderen YAMM-Installation (📦 Als Zip mit Dateien …) hier entpacken und mit Tags und Bewertungen in den Katalog aufnehmen"
          className={action}
        >
          📦 Zip importieren …
        </button>
        <button
          type="button"
          onClick={() => void rename()}
          disabled={busy || isRoot}
          className={action}
          title={isRoot ? "Medienordner (<Media> Root) bleiben, wie sie sind" : undefined}
        >
          ✎ Umbenennen
        </button>
        <button
          type="button"
          onClick={() => setMoving([current])}
          disabled={busy || isRoot}
          className={action}
          title={isRoot ? "Medienordner (<Media> Root) bleiben, wie sie sind" : "Ordner mit allem darin verschieben"}
        >
          ➜ Ordner verschieben …
        </button>
        {!isRoot && (
          <FolderRemove
            folder={current}
            onRemoved={(path) => onFolderRemoved?.(path)}
            disabled={busy}
            request={requested("remove")}
          />
        )}
        <FolderDelete
          folder={isRoot ? null : current}
          onDeleted={(job) => onFolderDeleted?.(String(job.params.folder), job.status === "done")}
          disabled={busy}
          request={requested("delete")}
        />
        <button
          type="button"
          onClick={() => setRenaming(true)}
          disabled={busy}
          className={action}
          title="Dateinamen der Katalogbilder hier (optional mit Unterordnern) einheitlich machen – erst eine Vorschau"
        >
          Aa Dateinamen vereinheitlichen …
        </button>
        {numbered && canSplit && (
          <button
            type="button"
            onClick={() => setSplitting(true)}
            disabled={busy}
            className={action}
            title="Nummerierte Unterordner (NN_name) auf eine Höchstzahl Bilder je Ordner bringen"
          >
            ⇶ Ordner aufteilen …
          </button>
        )}
        {!variants.entry && variants.set && (
          <button
            type="button"
            onClick={() => variants.set?.(current, true)}
            className={action}
            title="Varianten-Ordner: der Duplikat-Scan meldet die Bilder hier und darunter nicht untereinander, nur Kopien anderswo"
          >
            ≠ Keine Duplikate untereinander
          </button>
        )}
        {inCatalog > 0 && (
          <FolderSeries
            folder={current}
            onMade={() => onSeriesMade?.()}
            disabled={busy}
            className="border-l border-neutral-800 pl-2"
            request={requested("series")}
          />
        )}
        {images && images.length > 0 && (
          <span className="flex items-center gap-2 border-l border-neutral-800 pl-2 text-xs text-neutral-400">
            {selected.size > 0 ? (
              <>
                <span>{formatCount(selected.size)} ausgewählt</span>
                <button
                  type="button"
                  onClick={() => setMoving([...selected])}
                  disabled={busy}
                  className="rounded-md bg-sky-700 px-2.5 py-1 font-medium text-white hover:bg-sky-600 disabled:bg-neutral-700"
                >
                  ➜ Bilder verschieben …
                </button>
                <button type="button" onClick={() => setSelected(new Set())} className="hover:text-neutral-200">
                  Auswahl aufheben
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => setSelected(new Set(images.map((f) => f.path)))}
                className="hover:text-neutral-200"
                title="Strg+Klick wählt einzelne Bilder"
              >
                Alle auswählen
              </button>
            )}
          </span>
        )}
        <span className="text-xs" role="status">
          {move.job?.status === "queued" && <span className="text-amber-300/80">Wartet, bis die laufende Aufgabe fertig ist …</span>}
          {move.job?.status === "running" && (
            <span className="text-sky-300">
              Verschiebe … {formatCount(progress?.done)}/{formatCount(progress?.total)}
            </span>
          )}
          {move.error && <span className="text-red-300">{move.error}</span>}
          {split.job?.status === "queued" && <span className="text-amber-300/80">Wartet, bis die laufende Aufgabe fertig ist …</span>}
          {split.job?.status === "running" && (
            <span className="text-sky-300">
              Teile auf … {formatCount(split.job.progress?.done)}/{formatCount(split.job.progress?.total)}
            </span>
          )}
          {split.job?.status === "done" && split.job.params.parent === current && split.job.result && (
            <span className="text-neutral-400">
              Aufgeteilt: {Number(split.job.result.images) === 1 ? "1 Bild" : `${formatCount(split.job.result.images)} Bilder`}{" "}
              verschoben
              {Array.isArray(split.job.result.deleted) &&
                split.job.result.deleted.length > 0 &&
                ` · ${formatCount(split.job.result.deleted.length)} leere Ordner gelöscht`}
            </span>
          )}
          {split.error && <span className="text-red-300">{split.error}</span>}
          {renameFiles.job?.status === "queued" && <span className="text-amber-300/80">Wartet, bis die laufende Aufgabe fertig ist …</span>}
          {renameFiles.job?.status === "running" && (
            <span className="text-sky-300">
              Benenne um … {formatCount(renameFiles.job.progress?.done)}/{formatCount(renameFiles.job.progress?.total)} Ordner
            </span>
          )}
          {renameFiles.job?.status === "done" && renameFiles.job.params.dir === current && renameFiles.job.result && (
            <span className="text-neutral-400">
              Umbenannt: {formatCount(renameFiles.job.result.images)} Bilder ({formatCount(renameFiles.job.result.files)} Dateien)
              {Array.isArray(renameFiles.job.result.failed) &&
                renameFiles.job.result.failed.length > 0 &&
                ` · ${formatCount(renameFiles.job.result.failed.length)} Ordner zurückbenannt (Fehler)`}
              {" "}· zurücknehmen unter ⚙ → Verlauf
            </span>
          )}
          {renameFiles.error && <span className="text-red-300">{renameFiles.error}</span>}
        </span>
      </div>
      {error && (
        <p className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>
      )}
      {!images && !error && <p className="py-16 text-center text-neutral-500">lädt …</p>}
      {images?.length === 0 && <p className="py-16 text-center text-neutral-500">Keine Bilder in diesem Ordner.</p>}
      {images && images.length > 0 && (
        <ul className="grid gap-3" style={{ gridTemplateColumns: gridColumns(tileSize) }}>
          {images.map((file, i) => {
            const chosen = selected.has(file.path);
            const orientation = orientations ? orientationOf(file.width, file.height) : null;
            return (
              <li
                key={file.path}
                className="group relative"
                onMouseEnter={() => setHovered(file.path)}
                onMouseLeave={() => setHovered((h) => (h === file.path ? null : h))}
                onContextMenu={(e) => fileMenu(e, file.path)}
              >
                <button
                  type="button"
                  onClick={(e) => clickTile(e, file.path, i)}
                  className={`flex w-full flex-col overflow-hidden rounded-lg border bg-neutral-900 text-left ${
                    chosen ? "border-sky-500 ring-1 ring-sky-500" : "border-neutral-800 hover:border-neutral-600"
                  }`}
                  title={file.path}
                  aria-pressed={selected.size > 0 ? chosen : undefined}
                >
                  <span
                    className="relative flex aspect-square w-full items-center justify-center bg-[repeating-conic-gradient(#1c1c1c_0_25%,#141414_0_50%)] bg-[length:16px_16px]"
                    style={{ maxHeight: tileSize }}
                  >
                    <img
                      src={thumbnailUrl(file.path, tileSize <= 256 ? 256 : 512)}
                      alt={file.name}
                      loading="lazy"
                      className="max-h-full max-w-full object-contain"
                    />
                    {hovered === file.path && !isVideoName(file.name) && !isPdfName(file.name) && (
                      <ExifOverlay path={file.path} />
                    )}
                  </span>
                  <span className="flex flex-col gap-0.5 p-2 text-xs">
                    <span className="truncate text-neutral-100">{file.name}</span>
                    <span className="flex justify-between text-neutral-500">
                      <span title={orientation ? ORIENTATION_LABELS[orientation] : undefined}>
                        {orientation && <OrientationSign orientation={orientation} />}
                        {formatDimensions(file.width, file.height)}
                      </span>
                      <span>{formatBytes(file.size)}</span>
                    </span>
                  </span>
                </button>
                <input
                  type="checkbox"
                  checked={chosen}
                  onChange={() => toggle(file.path)}
                  className={`absolute top-2 left-2 size-4 accent-sky-500 ${
                    chosen || selected.size > 0 ? "" : "opacity-0 group-hover:opacity-100 focus:opacity-100"
                  }`}
                  aria-label={`${file.name} auswählen`}
                />
              </li>
            );
          })}
        </ul>
      )}
      {lightbox !== null && images && (
        <Lightbox items={fileItems(images)} index={lightbox} onIndex={setLightbox} onClose={() => setLightbox(null)} />
      )}
      {moving && (
        <MoveDialog
          sources={moving}
          start={moving.length === 1 && moving[0] === current ? parentDir(current) : current}
          onMove={(target) => start(moving, { target })}
          onClose={() => setMoving(null)}
        />
      )}
      {zipImport && (
        <ZipImportDialog
          folder={current}
          onDone={(job) => {
            setReloadKey((k) => k + 1);
            onImported(job);
          }}
          onClose={() => setZipImport(false)}
        />
      )}
      {splitting && <SplitDialog parent={current} onStart={startSplit} onClose={() => setSplitting(false)} />}
      {renaming && <RenameDialog target={{ dir: current }} onStart={startRename} onClose={() => setRenaming(false)} />}
      {menu?.of === "folder" && (
        <FolderMenu
          x={menu.x}
          y={menu.y}
          folder={current}
          isRoot={isRoot}
          inCatalog={inCatalog}
          busy={busy}
          onCommand={command}
          onClose={closeMenu}
        />
      )}
      {menu?.of === "files" && images && selected.size > 0 && (
        <FilesMenu
          x={menu.x}
          y={menu.y}
          names={chosenNames}
          total={images.length}
          busy={busy}
          onOpen={
            selected.size === 1 ? () => setLightbox(images.findIndex((f) => selected.has(f.path))) : undefined
          }
          onMove={() => setMoving([...selected])}
          onSelectAll={() => setSelected(new Set(images.map((f) => f.path)))}
          onClear={() => setSelected(new Set())}
          onClose={closeMenu}
        />
      )}
    </div>
  );
}
