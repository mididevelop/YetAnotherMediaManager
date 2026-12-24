import { useEffect, useState } from "react";
import { videoUpscaleApi } from "../api";
import type { CatalogImage, VideoUpscaleJob, VideoUpscaleOptions } from "../types";
import { sourceSize, videoTarget } from "../videoTarget";

interface Props {
  /** the selected videos and animated GIFs (all loaded) */
  videos: CatalogImage[];
  /** The job ended: these catalog videos may show their upscaled file now. */
  onFinished: (ids: number[]) => void;
}

const POLL_MS = 1500;
const BUTTON =
  "rounded-md border border-violet-700 px-2.5 py-1 text-xs font-medium text-violet-200 hover:bg-violet-900/50 disabled:border-neutral-700 disabled:text-neutral-500";
const active = (job: VideoUpscaleJob) => job.status === "queued" || job.status === "running";

/** One line of the preview: what becomes of a video. */
function previewLine(video: CatalogImage, maxSide: number): string {
  const size = sourceSize(video);
  if (!size) return `${video.filename}: Größe unbekannt (wird beim Start gelesen)`;
  const target = videoTarget(size[0], size[1], maxSide);
  const webp = video.media_type === "video" ? "" : ", animiertes WebP";
  return target
    ? `${video.filename}: ${size[0]} × ${size[1]} → ${target.width} × ${target.height} (KI ×${target.factor}${webp})`
    : `${video.filename}: schon ${size[0]} × ${size[1]}, bleibt`;
}

/** What a finished job did, in a few words. */
function outcome(job: VideoUpscaleJob): string {
  const count = (status: string) => job.videos.filter((v) => v.status === status).length;
  if (job.status === "cancelled") return "abgebrochen";
  if (job.status === "failed") return `fehlgeschlagen: ${job.error ?? ""}`;
  return [
    `${count("done")} hochskaliert`,
    count("skipped") ? `${count("skipped")} übersprungen` : null,
    count("failed") ? `${count("failed")} fehlgeschlagen` : null,
  ]
    .filter(Boolean)
    .join(", ");
}

/**
 * Upscaling the selected videos to the catalog's long side with Video2X (catalogs of type
 * "Digital Art"): a button with the preview of every video, then the progress of the job.
 */
export function VideoUpscaleControls({ videos, onFinished }: Props) {
  const [options, setOptions] = useState<VideoUpscaleOptions | null>(null);
  const [job, setJob] = useState<VideoUpscaleJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    videoUpscaleApi.options().then(
      (o) => alive && setOptions(o),
      (e: Error) => alive && setError(e.message),
    );
    return () => {
      alive = false;
    };
  }, []);

  const running = job !== null && active(job);
  const jobId = job?.id;
  useEffect(() => {
    if (!running || !jobId) return;
    const timer = window.setInterval(() => {
      videoUpscaleApi.job(jobId).then(
        (next) => {
          setJob(next);
          if (!active(next)) onFinished(next.videos.map((v) => v.image_id));
        },
        (e: Error) => setError(e.message),
      );
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [running, jobId, onFinished]);

  if (!options?.offered) return error ? <span className="text-xs text-red-300">{error}</span> : null;
  const sized = videos.map(sourceSize);
  const sides = options.sides?.length ? options.sides : [options.max_side];
  const where = options.beside_source
    ? "Ziel: neben dem Original (clip_x2.mp4, kleiner als die Standardgröße clip_x4_640.mp4, GIFs als anim_x4.webp); der Katalogeintrag zeigt danach die hochskalierte Datei, das Original lässt sich zurückholen."
    : "Ziel: der Ausgabeordner des Upscalers (Dateischutz); der Katalog behält das Original.";
  const nothingToDo = (side: number) => sized.every((size) => size && !videoTarget(size[0], size[1], side));
  const title = (side: number) =>
    options.reason
      ? `Video-Hochskalieren nicht verfügbar: ${options.reason}`
      : nothingToDo(side)
        ? `Die Auswahl hat schon ${side} Pixel an der langen Seite.`
        : [
            `Mit Video2X (${options.model}) auf ${side} Pixel an der langen Seite:`,
            ...videos.map((v) => previewLine(v, side)),
            side < options.max_side ? "Für sehr kleine Videos: weniger Vergrößerung, weniger sichtbare KI-Fehler." : null,
            where,
          ]
            .filter(Boolean)
            .join("\n");

  async function start(side: number) {
    setBusy(true);
    setError(null);
    try {
      setJob(await videoUpscaleApi.start(videos.map((v) => v.id), side));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex items-center gap-1.5">
      {sides.map((side, i) => (
        <button
          key={side}
          type="button"
          onClick={() => void start(side)}
          disabled={!options.available || busy || running || nothingToDo(side)}
          title={title(side)}
          className={BUTTON}
        >
          {i === 0 ? `⤢ Auf ${side} hochskalieren` : `auf ${side}`}
        </button>
      ))}
      {job && (
        <span className="text-xs text-violet-200" role="status">
          {running
            ? `Video ${Math.min(job.done + 1, job.total)}/${job.total} · ${job.phase === "encode" ? "kodiert" : "KI"} ${Math.round(job.fraction * 100)} %`
            : outcome(job)}
        </span>
      )}
      {error && (
        <span className="max-w-60 truncate text-xs text-red-300" title={error}>
          {error}
        </span>
      )}
    </div>
  );
}
