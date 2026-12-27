import { formatCount, Lightbox } from "@yamm/ui";
import { useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { catalogApi, catalogThumbnailUrl, imageVideoApi, type ImageVideoRequest } from "../api";
import { ActiveCatalog, useProtectedFiles } from "../catalog";
import {
  formatLength,
  loadSettings,
  MAX_FPS,
  MAX_REPEAT,
  MAX_SECONDS_PER_IMAGE,
  MIN_FPS,
  MIN_SECONDS_PER_IMAGE,
  saveSettings,
  effectiveFade,
  MAX_FADE_SECONDS,
  minFade,
  SLIDESHOW_FPS,
  type FitMode,
  type FrameOrder,
  type ImageVideoSettings,
  type Transition,
  type Pace,
  type VideoMode,
  type VideoSize,
} from "../imagevideo/settings";
import { MAX_MANUAL, moveItem } from "../imagevideo/order";
import type { CatalogImage, ImageVideoJob, ImageVideoPreview, ImageVideoSkipped } from "../types";
import { catalogLightboxItem } from "./catalogLightbox";

interface Props {
  /** the images of the video (stacks already expanded) */
  ids: number[];
  /** what the images are, for the heading ("12 ausgewählte Bilder", "Serie „Lauf“") */
  scope: string;
  /** start as this slideshow (from a show, a filter or a collection); else as an image sequence */
  preset?: ImageVideoSettings;
  /** The dialog closed; `job` is the finished video, if one was made. */
  onClose: (job: ImageVideoJob | null) => void;
}

const POLL_MS = 700;
const PREVIEW_DELAY_MS = 250;
/** most images of one video (the server's `MAX_IMAGES`) */
const MAX_IMAGES = 10_000;
const ACTIVE = new Set(["queued", "running"]);

const ORDER_LABELS: Record<FrameOrder, string> = {
  name: "Dateiname (frame_2 vor frame_10)",
  flow: "fließend (ähnliche Bilder nacheinander)",
  grid: "wie im Raster oder in der Diashow",
  date: "Aufnahmedatum",
};
const SIZE_LABELS: Record<VideoSize, string> = {
  first: "wie das erste Bild",
  "720": "720p",
  "1080": "1080p",
  "2160": "2160p (4K)",
};

/** A slideshow of a fixed size has the shape of a screen. */
const SCREEN_LABELS: Record<VideoSize, string> = {
  first: "wie das erste Bild",
  "720": "720p (1280 × 720)",
  "1080": "1080p (1920 × 1080)",
  "2160": "2160p (4K, 3840 × 2160)",
};
const FIT_LABELS: Record<FitMode, string> = {
  contain: "ganzes Bild auf Schwarz",
  blur: "ganzes Bild auf unscharfem Hintergrund",
  cover: "bildfüllend (Überstehendes abgeschnitten)",
};

/**
 * A number field for tenths of a second. It keeps what is being typed: the "0" on the way
 * to "0.3" is no valid time yet and must not be replaced by the last valid one.
 */
function SecondsInput({
  id,
  label,
  value,
  min,
  max,
  step,
  onChange,
}: {
  id?: string;
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (seconds: number) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <input
      id={id}
      type="number"
      min={min}
      max={max}
      step={step}
      value={draft ?? value}
      aria-label={label}
      onChange={(e) => {
        setDraft(e.target.value);
        const seconds = Number(e.target.value);
        const steps = seconds / step;
        if (seconds >= min && seconds <= max && Math.abs(steps - Math.round(steps)) < 1e-6) onChange(seconds);
      }}
      onBlur={() => setDraft(null)}
      className={`${fieldClass} w-20`}
    />
  );
}

/** The images a video leaves out, in words ("2 abgelehnte, 1 Video"); empty if none. */
export function describeSkipped(skipped: ImageVideoSkipped): string {
  const parts: [number, string, string][] = [
    [skipped.rejected, "abgelehntes", "abgelehnte"],
    [skipped.videos, "Video", "Videos"],
    [skipped.pdfs, "PDF", "PDFs"],
    [skipped.missing, "fehlende Datei", "fehlende Dateien"],
    [skipped.unknown, "entferntes Bild", "entfernte Bilder"],
  ];
  return parts
    .filter(([n]) => n > 0)
    .map(([n, one, many]) => `${n} ${n === 1 ? one : many}`)
    .join(", ");
}

const stem = (filename: string) => filename.replace(/\.[^.]+$/, "");

const fieldClass =
  "rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 outline-none focus:border-sky-500 disabled:opacity-50";

/**
 * "Video aus Bildern" (`specs/bildvideo.md`): an MP4 that lands in the catalog next to the
 * first image, as an image sequence (every image one frame) or as a slideshow. The images
 * stay as they are.
 */
export function ImageVideoDialog({ ids, scope, preset, onClose }: Props) {
  const catalog = useContext(ActiveCatalog)?.database ?? null;
  const protectedFiles = useProtectedFiles();
  const [settings, setSettings] = useState<ImageVideoSettings>(() => preset ?? loadSettings(catalog ?? ""));
  const [name, setName] = useState("");
  const [preview, setPreview] = useState<ImageVideoPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<ImageVideoJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [video, setVideo] = useState<CatalogImage | null>(null);
  // sorted by hand: the ids in their order and the file names shown in the list
  const [manual, setManual] = useState<number[] | null>(null);
  const [names, setNames] = useState<Record<number, string>>({});
  const dragged = useRef<number | null>(null);
  const running = job !== null && ACTIVE.has(job.status);
  const finished = job?.status === "done";
  const runningRef = useRef(running);
  runningRef.current = running;

  useEffect(() => {
    if (job) return;
    let current = true;
    setError(null);
    if (ids.length > MAX_IMAGES) {
      setPreview(null);
      setError(`${formatCount(ids.length)} Bilder sind zu viele für ein Video (höchstens ${formatCount(MAX_IMAGES)}).`);
      return;
    }
    const timer = setTimeout(() => {
      imageVideoApi
        .preview(request())
        .then((p) => current && setPreview(p))
        .catch((e: Error) => {
          if (!current) return;
          setPreview(null);
          setError(e.message);
        });
    }, PREVIEW_DELAY_MS);
    return () => {
      current = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids, settings, job, manual]);

  useEffect(() => {
    if (!job || !ACTIVE.has(job.status)) return;
    const timer = setTimeout(() => {
      imageVideoApi
        .job(job.id)
        .then(setJob)
        .catch((e: Error) => setError(e.message));
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job]);

  // before the paint, like the lightbox's: an Escape right after "▶ Ansehen" closes the video only
  useLayoutEffect(() => {
    function onKey(event: KeyboardEvent) {
      // defaultPrevented: the Escape closed the video shown above (React may have
      // re-rendered this dialog while the same key event is still being handled)
      if (event.key === "Escape" && !event.defaultPrevented && !runningRef.current && !video) onClose(null);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, video]);

  function change(patch: Partial<ImageVideoSettings>) {
    setSettings((current) => ({ ...current, ...patch }));
  }

  /** Switch between image sequence and slideshow: each has its own last settings. */
  function changeMode(mode: VideoMode) {
    setSettings(mode === preset?.mode ? preset : loadSettings(catalog ?? "", undefined, mode));
  }

  /** What the server gets: the chosen ids, or the hand-sorted ones in their order. */
  function request(): ImageVideoRequest {
    if (manual) return { ...settings, imageIds: manual, order: "manual", reverse: false, name };
    return { ...settings, imageIds: ids, name };
  }

  /** Sort by hand, starting from the order shown now (only usable images). */
  async function sortByHand() {
    if (!preview?.ids.length) return;
    const order = preview.ids;
    setManual(order);
    try {
      const found = await catalogApi.byId(order);
      setNames(Object.fromEntries(order.map((id) => [id, found[String(id)]?.filename ?? `#${id}`])));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function move(from: number, to: number) {
    setManual((current) => (current ? moveItem(current, from, to) : current));
  }

  async function start() {
    setBusy(true);
    setError(null);
    try {
      if (catalog !== null) saveSettings(catalog, settings);
      setJob(await imageVideoApi.start(request()));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function cancel() {
    if (job) setJob(await imageVideoApi.cancel(job.id));
  }

  async function show() {
    if (job?.image_id == null) return;
    try {
      const found = (await catalogApi.byId([job.image_id]))[String(job.image_id)];
      if (found) setVideo(found);
      else setError("Das Video ist nicht mehr im Katalog.");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (video) {
    return <Lightbox items={[catalogLightboxItem(video)]} index={0} onIndex={() => undefined} onClose={() => setVideo(null)} />;
  }

  const skipped = preview ? describeSkipped(preview.skipped) : "";
  const fade = effectiveFade(settings);
  const close = () => onClose(finished ? job : null);
  const locked = job !== null;
  const slideshow = settings.mode === "slideshow";
  const sizeLabels = slideshow ? SCREEN_LABELS : SIZE_LABELS;

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={() => !running && close()}
      role="dialog"
      aria-modal="true"
      aria-label="Video aus Bildern"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-2xl flex-col gap-3 overflow-y-auto rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">Video aus {scope}</h2>
        <p className="text-neutral-400">
          {slideshow
            ? "Jedes Bild steht für einige Sekunden, wie in der Diashow; Videos und PDFs fallen heraus."
            : "Jedes Bild wird ein Frame, etwa für die Einzelbilder einer Animation oder einen Zeitraffer."}{" "}
          Es entsteht eine MP4 {protectedFiles ? "im Ausgabeordner (Dateischutz)" : "neben dem ersten Bild"}; die Bilder bleiben unverändert.
        </p>

        <div className="flex items-start gap-3 rounded-md border border-neutral-800 bg-neutral-950 p-2">
          {preview?.first ? (
            <figure className="flex shrink-0 flex-col items-center gap-0.5">
              <img
                src={catalogThumbnailUrl(preview.first.id)}
                alt={`Erstes Bild: ${preview.first.filename}`}
                className="h-28 w-36 rounded bg-black object-contain"
              />
              <figcaption className="max-w-36 truncate text-[10px] text-neutral-500" title={preview.first.filename}>
                erstes Bild: {preview.first.filename}
              </figcaption>
            </figure>
          ) : (
            <div className="h-28 w-36 shrink-0 rounded bg-black" />
          )}
          <div className="flex min-w-0 flex-col gap-1" aria-live="polite">
            {preview ? (
              <>
                <p className="font-medium text-neutral-100" aria-label="Ergebnis">
                  {preview.images} {preview.images === 1 ? "Bild" : "Bilder"} → {preview.frames} Frames · {formatLength(preview.seconds)}
                </p>
                {skipped && <p className="text-xs text-amber-300">Übersprungen: {skipped}</p>}
                {preview.unordered > 0 && (
                  <p className="text-xs text-amber-300" title="Analyse für die Ähnlichkeitssuche (⚙ oder nach dem Import)">
                    {preview.unordered} {preview.unordered === 1 ? "Bild ist" : "Bilder sind"} noch nicht analysiert und
                    {preview.unordered === 1 ? " kommt" : " kommen"} ans Ende.
                  </p>
                )}
                {preview.images === 0 && <p className="text-xs text-red-300">Keines der Bilder kann in ein Video.</p>}
              </>
            ) : (
              !error && <p className="text-neutral-400">Wird berechnet …</p>
            )}
          </div>
        </div>

        <fieldset disabled={locked} className="grid grid-cols-[auto_1fr] items-center gap-x-3 gap-y-2">
          <label htmlFor="iv-mode" className="text-neutral-300">
            Art
          </label>
          <select
            id="iv-mode"
            value={settings.mode}
            onChange={(e) => changeMode(e.target.value as VideoMode)}
            className={`${fieldClass} justify-self-start`}
          >
            <option value="sequence">Bildfolge (jedes Bild ein Frame)</option>
            <option value="slideshow">Diashow (Sekunden pro Bild, Bildschirmformat)</option>
          </select>

          <label htmlFor="iv-pace" className="text-neutral-300">
            {slideshow ? "Anzeigedauer" : "Tempo"}
          </label>
          <span className="flex items-center gap-2">
            {settings.pace === "fps" ? (
              <input
                id="iv-pace"
                type="number"
                min={MIN_FPS}
                max={MAX_FPS}
                value={settings.fps}
                aria-label="Bilder pro Sekunde"
                onChange={(e) => {
                  const fps = Number(e.target.value);
                  if (Number.isInteger(fps) && fps >= MIN_FPS && fps <= MAX_FPS) change({ fps });
                }}
                className={`${fieldClass} w-20`}
              />
            ) : (
              <SecondsInput
                id="iv-pace"
                label="Sekunden pro Bild"
                min={slideshow ? 1 : MIN_SECONDS_PER_IMAGE}
                max={MAX_SECONDS_PER_IMAGE}
                step={slideshow ? 1 : 0.1}
                value={settings.secondsPerImage}
                onChange={(secondsPerImage) => change({ secondsPerImage })}
              />
            )}
            {slideshow ? (
              <>
                <span className="text-xs text-neutral-500">Sekunden pro Bild (1–{MAX_SECONDS_PER_IMAGE}), Bildrate</span>
                <select
                  value={settings.fps}
                  onChange={(e) => change({ fps: Number(e.target.value) })}
                  aria-label="Bildrate"
                  title="30 für Computer und Handy; 25 für Fernseher und Abspieler, die mit 50 Hz laufen"
                  className={fieldClass}
                >
                  {SLIDESHOW_FPS.map((fps) => (
                    <option key={fps} value={fps}>
                      {fps} fps
                    </option>
                  ))}
                </select>
              </>
            ) : (
              <select
                value={settings.pace}
                onChange={(e) => change({ pace: e.target.value as Pace })}
                aria-label="Einheit des Tempos"
                title="Bilder pro Sekunde für die Einzelbilder einer Animation, Sekunden pro Bild für Fotos"
                className={fieldClass}
              >
                <option value="fps">Bilder pro Sekunde ({MIN_FPS}–{MAX_FPS})</option>
                <option value="seconds">Sekunden pro Bild (0,1–{MAX_SECONDS_PER_IMAGE})</option>
              </select>
            )}
          </span>

          {settings.pace === "seconds" && (
            <>
              <label htmlFor="iv-transition" className="text-neutral-300">
                Übergang
              </label>
              <span className="flex items-center gap-2">
                <select
                  id="iv-transition"
                  value={settings.transition}
                  onChange={(e) => change({ transition: e.target.value as Transition })}
                  className={fieldClass}
                >
                  <option value="fade">Überblenden</option>
                  <option value="cut">Schnitt</option>
                </select>
                {settings.transition === "fade" && (
                  <>
                    <SecondsInput
                      label="Dauer des Überblendens"
                      min={minFade(settings.mode)}
                      max={MAX_FADE_SECONDS}
                      step={0.1}
                      value={settings.fadeSeconds}
                      onChange={(fadeSeconds) => change({ fadeSeconds })}
                    />
                    <span className="text-xs text-neutral-500">
                      s{fade === null ? " (Bilder zu kurz zum Überblenden: Schnitt)" : fade < settings.fadeSeconds ? ` (gekürzt auf ${formatCount(fade)} s: höchstens die halbe Zeit eines Bildes)` : ""}
                    </span>
                  </>
                )}
              </span>
            </>
          )}

          {!slideshow && (
            <>
              <label htmlFor="iv-repeat" className="text-neutral-300">
                Wiederholen
              </label>
              <span className="flex items-center gap-3">
                <select
                  id="iv-repeat"
                  value={settings.repeat}
                  onChange={(e) => change({ repeat: Number(e.target.value) })}
                  className={fieldClass}
                >
                  {Array.from({ length: MAX_REPEAT }, (_, i) => i + 1).map((n) => (
                    <option key={n} value={n}>
                      {n}×
                    </option>
                  ))}
                </select>
                <label className="flex items-center gap-1.5" title="Vorwärts und zurück, ohne die Endbilder doppelt zu zeigen">
                  <input type="checkbox" checked={settings.pingpong} onChange={(e) => change({ pingpong: e.target.checked })} />
                  Ping-Pong
                </label>
              </span>
            </>
          )}

          <label htmlFor="iv-order" className="text-neutral-300">
            Reihenfolge
          </label>
          <span className="flex items-center gap-3">
            <select
              id="iv-order"
              value={manual ? "manual" : settings.order}
              onChange={(e) => {
                if (e.target.value === "manual") void sortByHand();
                else {
                  setManual(null);
                  change({ order: e.target.value as FrameOrder });
                }
              }}
              className={fieldClass}
            >
              {(Object.keys(ORDER_LABELS) as FrameOrder[]).map((order) => (
                <option key={order} value={order}>
                  {ORDER_LABELS[order]}
                </option>
              ))}
              <option value="manual" disabled={!manual && !preview?.ids.length}>
                von Hand{preview && !preview.ids.length && !manual ? ` (bis ${MAX_MANUAL} Bilder)` : ""}
              </option>
            </select>
            {!manual && (
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={settings.reverse} onChange={(e) => change({ reverse: e.target.checked })} />
                umgedreht
              </label>
            )}
          </span>

          {manual && (
            <ol aria-label="Reihenfolge" className="col-span-2 flex max-h-64 flex-col gap-1 overflow-y-auto">
              {manual.map((id, index) => (
                <li
                  key={id}
                  draggable={!locked}
                  onDragStart={() => (dragged.current = index)}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault();
                    if (dragged.current !== null) move(dragged.current, index);
                    dragged.current = null;
                  }}
                  className="flex cursor-grab items-center gap-2 rounded-md border border-neutral-800 bg-neutral-950 px-2 py-1"
                >
                  <span className="w-7 text-right text-xs text-neutral-500">{index + 1}</span>
                  <img src={catalogThumbnailUrl(id)} alt="" loading="lazy" className="h-9 w-12 rounded bg-black object-contain" />
                  <span className="min-w-0 flex-1 truncate" title={names[id]}>
                    {names[id] ?? "…"}
                  </span>
                  <button
                    type="button"
                    disabled={index === 0}
                    onClick={() => move(index, index - 1)}
                    aria-label={`${names[id] ?? id} nach oben`}
                    className="rounded border border-neutral-700 px-2 py-0.5 hover:bg-neutral-800 disabled:opacity-30"
                  >
                    ▲
                  </button>
                  <button
                    type="button"
                    disabled={index === manual.length - 1}
                    onClick={() => move(index, index + 1)}
                    aria-label={`${names[id] ?? id} nach unten`}
                    className="rounded border border-neutral-700 px-2 py-0.5 hover:bg-neutral-800 disabled:opacity-30"
                  >
                    ▼
                  </button>
                </li>
              ))}
            </ol>
          )}

          <label htmlFor="iv-size" className="text-neutral-300">
            Größe
          </label>
          <select
            id="iv-size"
            value={settings.size}
            onChange={(e) => change({ size: e.target.value as VideoSize })}
            className={`${fieldClass} justify-self-start`}
          >
            {(Object.keys(sizeLabels) as VideoSize[]).map((size) => (
              <option key={size} value={size}>
                {sizeLabels[size]}
              </option>
            ))}
          </select>

          {slideshow && (
            <>
              <label htmlFor="iv-fit" className="text-neutral-300">
                Einpassen
              </label>
              <select
                id="iv-fit"
                value={settings.fit}
                onChange={(e) => change({ fit: e.target.value as FitMode })}
                className={`${fieldClass} justify-self-start`}
              >
                {(Object.keys(FIT_LABELS) as FitMode[]).map((fit) => (
                  <option key={fit} value={fit}>
                    {FIT_LABELS[fit]}
                  </option>
                ))}
              </select>
            </>
          )}

          <label htmlFor="iv-name" className="text-neutral-300">
            Dateiname
          </label>
          <span className="flex items-center gap-2">
            <input
              id="iv-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={preview?.first ? `${stem(preview.first.filename)}_video` : ""}
              className={`${fieldClass} min-w-0 flex-1`}
            />
            <span className="text-neutral-500">.mp4</span>
          </span>

          <span />
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={settings.inherit} onChange={(e) => change({ inherit: e.target.checked })} />
            Bewertung, Texte und Tags des ersten Bildes übernehmen
          </label>
        </fieldset>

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
            <>
              <button
                type="button"
                onClick={() => onClose(null)}
                title="Der Job läuft weiter; sein Stand steht in der Jobs-Übersicht (⟳)"
                className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800"
              >
                Im Hintergrund
              </button>
              <button
                type="button"
                onClick={() => void cancel()}
                className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800"
              >
                Abbrechen
              </button>
            </>
          ) : (
            <button type="button" onClick={close} className="rounded-lg border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
              {job ? "Schließen" : "Abbrechen"}
            </button>
          )}
          {finished && (
            <button
              type="button"
              onClick={() => void show()}
              className="rounded-lg bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500"
            >
              ▶ Ansehen
            </button>
          )}
          {!job && (
            <button
              type="button"
              onClick={() => void start()}
              disabled={busy || !preview || preview.images === 0}
              className="rounded-lg bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500 disabled:bg-neutral-800 disabled:text-neutral-500"
            >
              Video erstellen
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
