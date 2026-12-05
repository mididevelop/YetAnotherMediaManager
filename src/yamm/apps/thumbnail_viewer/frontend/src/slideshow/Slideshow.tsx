import { useCallback, useEffect, useRef, useState } from "react";
import { catalogDisplayUrl } from "../api";
import type { CatalogImage } from "../types";
import type { Playlist } from "./playlist.ts";
import type { SlideshowSettings } from "./settings.ts";
import {
  type Clock,
  LOAD_TIMEOUT_MS,
  pauseClock,
  remainingMs,
  resumeClock,
  startClock,
  stepSeconds,
  videoDurationMs,
  withDuration,
} from "./timing.ts";

interface Props {
  /** The images, the first one fetched already. */
  playlist: Playlist<CatalogImage>;
  settings: SlideshowSettings;
  /** The show changed a setting (display time, mixing): remember it. */
  onSettings: (settings: SlideshowSettings) => void;
  /** End the show; `error` says why it could not go on. */
  onClose: (error?: string) => void;
}

/** How long a short message (new display time, "Ende") stays. */
const FLASH_MS = 1500;
/** Decoded images kept for going back and forth. */
const KEPT_IMAGES = 6;

const sourceOf = (image: CatalogImage) => catalogDisplayUrl(image.id, image.filename);

/** Wait until `url` is decoded (true) or failed or took longer than `LOAD_TIMEOUT_MS` (false). */
function decode(url: string): Promise<boolean> {
  const image = new Image();
  image.decoding = "async";
  image.src = url;
  return Promise.race([
    image.decode().then(
      () => true,
      () => false,
    ),
    new Promise<boolean>((resolve) => setTimeout(() => resolve(false), LOAD_TIMEOUT_MS)),
  ]);
}

/**
 * Full-screen player of catalog images (`specs/diashow.md` 4.3–4.5): one image after the
 * other, each shown once decoded, then for the display time; keys for pause, back and
 * forth, display time, mixing and full screen. The screen stays on while the show runs.
 */
export function Slideshow({ playlist, settings, onSettings, onClose }: Props) {
  const [shown, setShown] = useState<CatalogImage | null>(null);
  const [clock, setClock] = useState<Clock | null>(null);
  const [paused, setPaused] = useState(false);
  // the last image of a show without loop was shown
  const [ended, setEnded] = useState(false);
  const [flash, setFlash] = useState<string | null>(null);
  // the playlist changed (images dropped, mixed): position and count
  const [, setVersion] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  // the latest navigation; older ones stop once they notice
  const navigation = useRef(0);
  const decoded = useRef(new Map<string, Promise<boolean>>());
  const pausedRef = useRef(false);
  // paused because the tab was hidden (runs again when it is back)
  const hiddenPause = useRef(false);
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const say = useCallback((text: string) => setFlash(text), []);
  useEffect(() => {
    if (flash === null) return;
    const timer = setTimeout(() => setFlash(null), FLASH_MS);
    return () => clearTimeout(timer);
  }, [flash]);

  /** Decode `url` once per show (the latest `KEPT_IMAGES` are kept). */
  const load = useCallback((url: string): Promise<boolean> => {
    const cache = decoded.current;
    let done = cache.get(url);
    if (!done) {
      done = decode(url);
      cache.set(url, done);
      if (cache.size > KEPT_IMAGES) cache.delete(cache.keys().next().value!);
    }
    return done;
  }, []);

  /** Fetch and decode the next two images while the current one is shown. */
  const loadAhead = useCallback(() => {
    playlist
      .fetchAhead(2)
      .then(() => {
        for (const offset of [1, 2]) {
          const next = playlist.peek(offset);
          if (next && next.media_type === "image") void load(sourceOf(next));
        }
      })
      .catch(() => undefined); // fetched again when it is its turn
  }, [playlist, load]);

  const durationOf = (image: CatalogImage) => {
    const s = settingsRef.current;
    if (image.media_type !== "video") return s.seconds * 1000;
    return videoDurationMs(s.video === "max" ? "max" : "end", s.videoMaxSeconds);
  };

  /**
   * Move with `move` (none: show the current image), wait until the image is decoded and
   * show it; images that do not load within the time are skipped.
   */
  const go = useCallback(
    async (move: (() => boolean) | null) => {
      const token = ++navigation.current;
      if (move && !move()) {
        setEnded(true);
        pausedRef.current = true;
        setPaused(true);
        say("Ende der Diashow");
        return;
      }
      setEnded(false);
      setVersion((v) => v + 1);
      let image: CatalogImage | undefined;
      try {
        for (;;) {
          image = await playlist.current();
          if (token !== navigation.current) return;
          if (!image) {
            onCloseRef.current("Keine Bilder für die Diashow");
            return;
          }
          if (image.media_type === "video" || (await load(sourceOf(image)))) break;
          if (token !== navigation.current) return;
          playlist.skip(image.id);
          setVersion((v) => v + 1);
          say(playlist.failed === 1 ? "1 Bild nicht geladen" : `${playlist.failed} Bilder nicht geladen`);
        }
      } catch (e) {
        if (token === navigation.current) onCloseRef.current((e as Error).message);
        return;
      }
      if (token !== navigation.current) return;
      setShown(image);
      setClock(startClock(durationOf(image), Date.now(), pausedRef.current));
      setVersion((v) => v + 1);
      loadAhead();
    },
    // durationOf reads the settings through a ref
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [playlist, load, loadAhead, say],
  );

  const setRunning = useCallback((run: boolean) => {
    pausedRef.current = !run;
    setPaused(!run);
    setClock((c) => c && (run ? resumeClock(c, Date.now()) : pauseClock(c, Date.now())));
  }, []);

  // the first image (fetched before the show opened)
  useEffect(() => {
    void go(null);
  }, [go]);

  // the clock: next image when the shown one's time is over
  useEffect(() => {
    if (!clock || paused || ended) return;
    const left = remainingMs(clock, Date.now());
    if (!Number.isFinite(left)) return; // a video until its end
    const timer = setTimeout(() => void go(() => playlist.next()), left);
    return () => clearTimeout(timer);
  }, [clock, paused, ended, go, playlist]);

  // a video pauses with the show
  useEffect(() => {
    const player = video.current;
    if (!player) return;
    if (paused) player.pause();
    else void player.play().catch(() => undefined);
  }, [paused, shown]);

  // a hidden tab pauses the show; it runs on when the tab is back
  useEffect(() => {
    function onVisibility() {
      if (document.hidden) {
        if (pausedRef.current) return;
        hiddenPause.current = true;
        setRunning(false);
      } else if (hiddenPause.current) {
        hiddenPause.current = false;
        setRunning(true);
      }
    }
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [setRunning]);

  // the screen stays on while the show runs (where the browser offers it)
  useEffect(() => {
    if (paused) return;
    let lock: WakeLockSentinel | null = null;
    let released = false;
    navigator.wakeLock
      ?.request("screen")
      .then((sentinel) => {
        if (released) void sentinel.release().catch(() => undefined);
        else lock = sentinel;
      })
      .catch(() => undefined);
    return () => {
      released = true;
      void lock?.release().catch(() => undefined);
    };
  }, [paused]);

  const toggleFullscreen = useCallback(() => {
    if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    else void root.current?.requestFullscreen().catch(() => say("Vollbild nicht möglich"));
  }, [say]);

  // full screen from the start (leaving it keeps the show running in the window)
  useEffect(() => {
    const element = root.current;
    if (settingsRef.current.fullscreen && !document.fullscreenElement) {
      void element?.requestFullscreen().catch(() => undefined);
    }
    return () => {
      if (element && document.fullscreenElement === element) void document.exitFullscreen().catch(() => undefined);
    };
  }, []);

  const changeSeconds = useCallback(
    (direction: 1 | -1) => {
      const seconds = stepSeconds(settingsRef.current.seconds, direction);
      onSettings({ ...settingsRef.current, seconds });
      if (shown?.media_type !== "video") setClock((c) => c && withDuration(c, seconds * 1000));
      say(`Anzeigedauer ${seconds} s`);
    },
    [onSettings, say, shown],
  );

  const toggleMixed = useCallback(() => {
    const shuffle = !playlist.mixed;
    playlist.setMixed(shuffle);
    onSettings({ ...settingsRef.current, shuffle });
    setVersion((v) => v + 1);
    say(shuffle ? "Gemischt (ab diesem Bild)" : "Reihenfolge wie im Filter");
    loadAhead();
  }, [playlist, onSettings, say, loadAhead]);

  // the show is modal: every key is its own (browser shortcuts keep working)
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      event.stopPropagation();
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      switch (event.key) {
        case " ":
          if (ended) void go(() => (playlist.first(), true));
          else setRunning(pausedRef.current);
          break;
        case "ArrowRight":
          void go(() => playlist.next());
          break;
        case "ArrowLeft":
          void go(() => playlist.previous());
          break;
        case "Home":
          void go(() => (playlist.first(), true));
          break;
        case "End":
          void go(() => (playlist.last(), true));
          break;
        case "+":
          changeSeconds(1);
          break;
        case "-":
          changeSeconds(-1);
          break;
        case "f":
        case "F":
          toggleFullscreen();
          break;
        case "m":
        case "M":
          toggleMixed();
          break;
        case "Escape":
          onCloseRef.current();
          break;
        default:
          return;
      }
      event.preventDefault();
    }
    // capture: before the keys of the grid behind the show
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [ended, go, playlist, setRunning, changeSeconds, toggleFullscreen, toggleMixed]);

  const fit = settings.fit === "cover" ? "object-cover" : "object-contain";
  const position = playlist.length ? `${playlist.index + 1} / ${playlist.length}` : "";
  return (
    <div
      ref={root}
      role="dialog"
      aria-modal="true"
      aria-label="Diashow"
      data-paused={paused || undefined}
      className="group fixed inset-0 z-[60] bg-black select-none"
    >
      {shown?.media_type === "video" ? (
        <video
          ref={video}
          key={shown.id}
          src={sourceOf(shown)}
          aria-label={shown.title || shown.filename}
          autoPlay={!paused}
          muted={settings.muted}
          playsInline
          onEnded={() => void go(() => playlist.next())}
          onError={() => {
            playlist.skip(shown.id);
            void go(null);
          }}
          className={`h-full w-full ${fit}`}
        />
      ) : shown ? (
        <img
          key={shown.id}
          src={sourceOf(shown)}
          alt={shown.title || shown.filename}
          draggable={false}
          className={`h-full w-full ${fit}`}
        />
      ) : (
        <p className="grid h-full place-items-center text-sm text-neutral-500">lädt …</p>
      )}
      <p className="sr-only" aria-label="Position">
        {position}
      </p>
      {paused && !ended && (
        <p className="pointer-events-none absolute top-4 left-4 rounded bg-black/60 px-2 py-1 text-sm text-white/80">❚❚ Pause</p>
      )}
      {flash && (
        <p
          role="status"
          className="pointer-events-none absolute bottom-8 left-1/2 -translate-x-1/2 rounded bg-black/70 px-3 py-1.5 text-sm text-white"
        >
          {flash}
        </p>
      )}
      <button
        type="button"
        onClick={() => onClose()}
        title="Diashow beenden (Esc) · Leertaste: Pause · ← →: blättern · + −: Anzeigedauer · M: mischen · F: Vollbild"
        aria-label="Diashow beenden"
        className="absolute top-3 right-3 rounded-md bg-black/50 px-2.5 py-1 text-white/70 opacity-0 transition-opacity group-hover:opacity-100 hover:text-white focus-visible:opacity-100"
      >
        ✕
      </button>
    </div>
  );
}
