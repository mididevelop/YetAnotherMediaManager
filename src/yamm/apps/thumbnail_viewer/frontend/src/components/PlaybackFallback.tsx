import { useEffect, useState } from "react";
import { catalogApi, catalogThumbnailUrl } from "../api";
import type { CatalogImage, Playback } from "../types";

const POLL_MS = 1000;

/**
 * Shown in the lightbox when the browser cannot play a video: offers a playable copy
 * (repacked or encoded as H.264/AAC in the background) and plays it once it exists.
 */
export function PlaybackFallback({ image }: { image: CatalogImage }) {
  const [playback, setPlayback] = useState<Playback | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    catalogApi.playback(image.id).then((p) => alive && setPlayback(p), (e: unknown) => alive && setError(String(e)));
    return () => {
      alive = false;
    };
  }, [image.id]);

  const active = playback?.state === "queued" || playback?.state === "running";
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => {
      catalogApi.playback(image.id).then(setPlayback, (e: unknown) => setError(String(e)));
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [active, image.id]);

  const run = (call: (id: number) => Promise<Playback>) => {
    setError(null);
    call(image.id).then(setPlayback, (e: unknown) => setError(String(e)));
  };

  if (playback?.state === "ready" && playback.url && !failed) {
    return (
      <video
        key={playback.url}
        src={playback.url}
        poster={catalogThumbnailUrl(image.id, 512, image.filename)}
        controls
        autoPlay
        onError={() => setFailed(true)}
        className="max-h-full max-w-full"
        onClick={(e) => e.stopPropagation()}
      />
    );
  }

  const button = "rounded bg-violet-900/60 px-3 py-1 text-sm text-violet-100 hover:bg-violet-700 disabled:opacity-50";
  const native = playback?.plan === "native";
  return (
    <div className="flex max-h-full max-w-full flex-col items-center gap-3 text-center" onClick={(e) => e.stopPropagation()}>
      <img
        src={catalogThumbnailUrl(image.id, 512, image.filename)}
        alt={image.filename}
        className="max-h-[60vh] max-w-full object-contain opacity-60"
      />
      <p className="text-sm text-amber-200">
        {failed
          ? "Auch die umgewandelte Kopie kann der Browser nicht abspielen."
          : native
            ? "Das Format wäre browsertauglich, dieser Browser kann den Codec aber nicht abspielen."
            : "Dieses Video kann der Browser nicht abspielen."}
      </p>
      {active && playback && (
        <div className="w-64 text-xs text-neutral-300">
          <div className="h-2 overflow-hidden rounded bg-neutral-800">
            <div className="h-full bg-violet-500 transition-all" style={{ width: `${Math.round(playback.progress * 100)}%` }} />
          </div>
          <p className="mt-1">
            {playback.state === "queued" ? "Wartet …" : `Wird umgewandelt … ${Math.round(playback.progress * 100)} %`}
          </p>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-center gap-2">
        {active ? (
          <button type="button" className={button} onClick={() => run(catalogApi.cancelPlayback)}>
            Abbrechen
          </button>
        ) : (
          !native && (
            <button type="button" className={button} disabled={playback === null} onClick={() => run(catalogApi.startPlayback)}>
              ▶ In Browser-Format umwandeln
            </button>
          )
        )}
        <a href={`/api/catalog/images/${image.id}/file`} download={image.filename} className={button}>
          ⬇ Datei herunterladen
        </a>
      </div>
      {playback?.state === "failed" && <p className="text-xs text-red-300">Umwandeln fehlgeschlagen: {playback.error}</p>}
      {error && <p className="text-xs text-red-300">{error}</p>}
    </div>
  );
}
