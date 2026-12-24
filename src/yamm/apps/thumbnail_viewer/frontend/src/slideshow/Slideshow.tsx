import { useCallback, useEffect, useRef, useState, type CSSProperties, type TouchEvent } from "react";
import { catalogApi, catalogDisplayUrl, catalogThumbnailUrl, fileKey, thumbKey } from "../api";
import { editForKey } from "../keys";
import type { CatalogImage, ImageEdit } from "../types";
import { slideshowCommand } from "./keys.ts";
import type { Playlist } from "./playlist.ts";
import { nextOverlay, type Overlay, type SlideshowSettings } from "./settings.ts";
import { SlideshowBar } from "./SlideshowBar";
import { SlideshowInfo } from "./SlideshowInfo";
import {
  type Clock,
  LOAD_TIMEOUT_MS,
  pauseClock,
  remainingMs,
  resumeClock,
  startClock,
  stepSeconds,
  transitionMs,
  videoDurationMs,
  withDuration,
} from "./timing.ts";

/** How a show ended: why it could not go on, and the images whose metadata it changed. */
export interface SlideshowEnd {
  error?: string;
  edited: number[];
  /** The show shall become a video: its images in the order played. */
  video?: number[];
}

interface Props {
  /** The images, the first one fetched already. */
  playlist: Playlist<CatalogImage>;
  settings: SlideshowSettings;
  /** The show changed a setting (display time, mixing, overlay): remember it. */
  onSettings: (settings: SlideshowSettings) => void;
  /** Offer to make a video of the show. */
  canVideo: boolean;
  onClose: (end: SlideshowEnd) => void;
}

/** How long a short message (new display time, "Ende") stays. */
const FLASH_MS = 1500;
/** How long the short overlay stays after a change of image or rating. */
const INFO_MS = 3000;
/** How long the controls stay after the mouse stopped. */
const BAR_MS = 2000;
/** A touch moved this far sideways is a swipe, not a tap. */
const SWIPE_PX = 50;
/** Decoded images kept for going back and forth. */
const KEPT_IMAGES = 6;

const OVERLAY_NAMES: Record<Overlay, string> = { off: "aus", short: "kurz", full: "ausführlich" };

const sourceOf = (image: CatalogImage) => catalogDisplayUrl(image.id, fileKey(image));
/** The poster frame of a video (shown until it plays). */
const posterOf = (image: CatalogImage) => catalogThumbnailUrl(image.id, 512, thumbKey(image));
const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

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

/** A timer that can be restarted (the latest call wins). */
function useRestartableTimer(): [(ms: number, action: () => void) => void, () => void] {
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const stop = useCallback(() => clearTimeout(timer.current), []);
  const start = useCallback(
    (ms: number, action: () => void) => {
      stop();
      timer.current = setTimeout(action, ms);
    },
    [stop],
  );
  useEffect(() => stop, [stop]);
  return [start, stop];
}

/**
 * Full-screen player of catalog images (`specs/diashow.md` 4.3–4.5): one image after the
 * other, each shown once decoded (cut or cross-fade), then for the display time. Keys and
 * the controls (shown when the mouse moves) pause, page, change the display time, mix and
 * switch full screen; the rating keys rate the shown image, a rejected one leaves the show.
 * The screen stays on while the show runs.
 */
export function Slideshow({ playlist, settings, onSettings, canVideo, onClose }: Props) {
  const [shown, setShown] = useState<CatalogImage | null>(null);
  // the image fading out under the shown one
  const [behind, setBehind] = useState<CatalogImage | null>(null);
  const [fadeMs, setFadeMs] = useState(0);
  const [clock, setClock] = useState<Clock | null>(null);
  const [paused, setPaused] = useState(false);
  // the last image of a show without loop was shown
  const [ended, setEnded] = useState(false);
  const [flash, setFlash] = useState<string | null>(null);
  const [infoShown, setInfoShown] = useState(false);
  const [barShown, setBarShown] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  // the playlist changed (images dropped, mixed): position and count
  const [, setVersion] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  // the shown video has started playing (its clock runs from then on)
  const videoStarted = useRef(false);
  // counts the images shown: the same video again (a show of one) starts anew
  const [shownCount, setShownCount] = useState(0);
  const shownRef = useRef<CatalogImage | null>(null);
  // the latest navigation; older ones stop once they notice
  const navigation = useRef(0);
  const decoded = useRef(new Map<string, Promise<boolean>>());
  const pausedRef = useRef(false);
  // paused because the tab was hidden (runs again when it is back)
  const hiddenPause = useRef(false);
  const edited = useRef(new Set<number>());
  const overBar = useRef(false);
  const touch = useRef<{ x: number; y: number } | null>(null);
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const [infoTimer] = useRestartableTimer();
  const [barTimer, stopBarTimer] = useRestartableTimer();

  const close = useCallback((error?: string) => onCloseRef.current({ error, edited: [...edited.current] }), []);

  const makeVideo = useCallback(
    () => onCloseRef.current({ edited: [...edited.current], video: [...playlist.ids] }),
    [playlist],
  );

  const say = useCallback((text: string) => setFlash(text), []);
  useEffect(() => {
    if (flash === null) return;
    const timer = setTimeout(() => setFlash(null), FLASH_MS);
    return () => clearTimeout(timer);
  }, [flash]);

  /** Show the short overlay for a while (a new image, a new rating). */
  const pulseInfo = useCallback(() => {
    setInfoShown(true);
    infoTimer(INFO_MS, () => setInfoShown(false));
  }, [infoTimer]);

  /** Show the controls until the mouse rests (or stays over them). */
  const showBar = useCallback(() => {
    setBarShown(true);
    if (overBar.current) stopBarTimer();
    else barTimer(BAR_MS, () => setBarShown(false));
  }, [barTimer, stopBarTimer]);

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
          if (next) void load(next.media_type === "video" ? posterOf(next) : sourceOf(next));
        }
      })
      .catch(() => undefined); // fetched again when it is its turn
  }, [playlist, load]);

  const durationOf = useCallback((image: CatalogImage) => {
    const s = settingsRef.current;
    if (image.media_type !== "video") return s.seconds * 1000;
    return videoDurationMs(s.video === "max" ? "max" : "end", s.videoMaxSeconds);
  }, []);

  /** Show `image` now: fade from the one before, start its clock once it is fully there. */
  const reveal = useCallback(
    (image: CatalogImage) => {
      const previous = shownRef.current;
      const s = settingsRef.current;
      const fade = transitionMs(s.transition, s.fadeSeconds, { first: previous === null, reducedMotion: reducedMotion() });
      setBehind(fade && previous && previous.id !== image.id && previous.media_type === "image" ? previous : null);
      setFadeMs(fade);
      shownRef.current = image;
      setShown(image);
      setShownCount((n) => n + 1);
      // a video's clock starts once it plays (see `videoPlaying`)
      videoStarted.current = false;
      setClock(image.media_type === "video" ? null : startClock(durationOf(image) + fade, Date.now(), pausedRef.current));
      if (s.overlay === "short") pulseInfo();
    },
    [durationOf, pulseInfo],
  );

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
            close("Keine Bilder für die Diashow");
            return;
          }
          if (image.media_type === "video" || (await load(sourceOf(image)))) break;
          if (token !== navigation.current) return;
          playlist.skip(image.id);
          setVersion((v) => v + 1);
          say(playlist.failed === 1 ? "1 Bild nicht geladen" : `${playlist.failed} Bilder nicht geladen`);
        }
      } catch (e) {
        if (token === navigation.current) close((e as Error).message);
        return;
      }
      if (token !== navigation.current) return;
      reveal(image);
      setVersion((v) => v + 1);
      loadAhead();
    },
    [playlist, load, loadAhead, say, close, reveal],
  );

  const next = useCallback(() => void go(() => playlist.next()), [go, playlist]);
  const previous = useCallback(() => void go(() => playlist.previous()), [go, playlist]);
  const again = useCallback(() => void go(() => (playlist.first(), true)), [go, playlist]);

  const setRunning = useCallback((run: boolean) => {
    pausedRef.current = !run;
    setPaused(!run);
    setClock((c) => c && (run ? resumeClock(c, Date.now()) : pauseClock(c, Date.now())));
  }, []);

  const togglePause = useCallback(() => {
    if (ended) again();
    else setRunning(pausedRef.current);
  }, [ended, again, setRunning]);

  // the first image (fetched before the show opened)
  useEffect(() => {
    void go(null);
  }, [go]);

  // the clock: next image when the shown one's time is over
  useEffect(() => {
    if (!clock || paused || ended) return;
    const left = remainingMs(clock, Date.now());
    if (!Number.isFinite(left)) return; // a video until its end
    const timer = setTimeout(next, left);
    return () => clearTimeout(timer);
  }, [clock, paused, ended, next]);

  // the faded-out image goes once the fade is done
  useEffect(() => {
    if (!behind) return;
    const timer = setTimeout(() => setBehind(null), fadeMs);
    return () => clearTimeout(timer);
  }, [behind, fadeMs]);

  /** The shown video cannot be played: skip it (no conversion offered in the show). */
  const skipVideo = useCallback(
    (image: CatalogImage) => {
      if (shownRef.current?.id !== image.id) return;
      playlist.skip(image.id);
      setVersion((v) => v + 1);
      say(`${image.filename}: Video nicht abspielbar – übersprungen`);
      void go(null);
    },
    [playlist, say, go],
  );

  /** The video plays: its clock starts (the first time only). */
  const videoPlaying = useCallback(() => {
    const image = shownRef.current;
    if (!image || image.media_type !== "video" || videoStarted.current) return;
    videoStarted.current = true;
    setClock(startClock(durationOf(image), Date.now(), pausedRef.current));
  }, [durationOf]);

  // a video pauses with the show; a browser that blocks sound gets it muted
  useEffect(() => {
    const player = video.current;
    if (!player) return;
    if (paused) {
      player.pause();
      return;
    }
    player.play().catch((e: unknown) => {
      if (!(e instanceof DOMException && e.name === "NotAllowedError") || player.muted) return;
      player.muted = true;
      say("Ton vom Browser blockiert – Video stumm");
      void player.play().catch(() => undefined);
    });
  }, [paused, shown?.id, shownCount, say]);

  // a video that does not load within the time is skipped, like an image
  useEffect(() => {
    const player = video.current;
    const image = shownRef.current;
    if (!player || !image || image.media_type !== "video") return;
    const timer = setTimeout(() => {
      if (player.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) skipVideo(image);
    }, LOAD_TIMEOUT_MS);
    return () => clearTimeout(timer);
  }, [shownCount, skipVideo]);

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
    const onChange = () => setFullscreen(document.fullscreenElement !== null);
    document.addEventListener("fullscreenchange", onChange);
    if (settingsRef.current.fullscreen && !document.fullscreenElement) {
      void element?.requestFullscreen().catch(() => undefined);
    }
    return () => {
      document.removeEventListener("fullscreenchange", onChange);
      if (element && document.fullscreenElement === element) void document.exitFullscreen().catch(() => undefined);
    };
  }, []);

  const changeSeconds = useCallback(
    (direction: 1 | -1) => {
      const seconds = stepSeconds(settingsRef.current.seconds, direction);
      onSettings({ ...settingsRef.current, seconds });
      if (shownRef.current?.media_type !== "video") setClock((c) => c && withDuration(c, seconds * 1000 + fadeMs));
      say(`Anzeigedauer ${seconds} s`);
    },
    [onSettings, say, fadeMs],
  );

  const toggleMixed = useCallback(() => {
    const shuffle = !playlist.mixed;
    playlist.setMixed(shuffle);
    onSettings({ ...settingsRef.current, shuffle });
    setVersion((v) => v + 1);
    say(shuffle ? "Gemischt (ab diesem Bild)" : "Reihenfolge wie im Filter");
    loadAhead();
  }, [playlist, onSettings, say, loadAhead]);

  const cycleOverlay = useCallback(() => {
    const overlay = nextOverlay(settingsRef.current.overlay);
    onSettings({ ...settingsRef.current, overlay });
    if (overlay === "short") pulseInfo();
    say(`Einblendung: ${OVERLAY_NAMES[overlay]}`);
  }, [onSettings, pulseInfo, say]);

  /** Rate, reject or label the shown image; a rejected one leaves the show at once. */
  const edit = useCallback(
    async (change: ImageEdit) => {
      const image = shownRef.current;
      if (!image) return;
      let updated: CatalogImage;
      try {
        const changed = await catalogApi.editImages([image.id], change);
        const meta = changed[String(image.id)];
        updated = meta ? { ...image, ...meta } : image;
      } catch (e) {
        say(`Nicht gespeichert: ${(e as Error).message}`);
        return;
      }
      edited.current.add(image.id);
      if (updated.rejected) {
        playlist.remove(image.id);
        if (!playlist.length) {
          close(); // nothing left to show
          return;
        }
        say("Abgelehnt – im Raster rückgängig");
        void go(null);
        return;
      }
      playlist.update(image.id, updated);
      if (shownRef.current?.id !== image.id) return; // the show moved on meanwhile
      shownRef.current = updated;
      setShown(updated);
      // the clock starts anew, so the change can be seen
      setClock(startClock(durationOf(updated), Date.now(), pausedRef.current));
      pulseInfo();
    },
    [playlist, go, say, close, durationOf, pulseInfo],
  );

  // the show is modal: every key is its own (browser shortcuts keep working)
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      event.stopPropagation();
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const command = slideshowCommand(event);
      switch (command) {
        case "pause":
          togglePause();
          break;
        case "next":
          next();
          break;
        case "previous":
          previous();
          break;
        case "first":
          again();
          break;
        case "last":
          void go(() => (playlist.last(), true));
          break;
        case "longer":
          changeSeconds(1);
          break;
        case "shorter":
          changeSeconds(-1);
          break;
        case "fullscreen":
          toggleFullscreen();
          break;
        case "mixed":
          toggleMixed();
          break;
        case "overlay":
          cycleOverlay();
          break;
        case "close":
          close();
          break;
        case null: {
          // 0–5 stars, R reject, F1–F5 color labels
          const change = shownRef.current && editForKey(event, [shownRef.current]);
          if (!change) return;
          void edit(change);
        }
      }
      event.preventDefault();
    }
    // capture: before the keys of the grid behind the show
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [go, playlist, togglePause, next, previous, again, changeSeconds, toggleFullscreen, toggleMixed, cycleOverlay, edit, close]);

  function onTouchStart(event: TouchEvent) {
    const t = event.touches[0];
    touch.current = t ? { x: t.clientX, y: t.clientY } : null;
  }

  /** Swiping sideways pages, a tap shows the controls. */
  function onTouchEnd(event: TouchEvent) {
    const start = touch.current;
    const t = event.changedTouches[0];
    touch.current = null;
    if (!start || !t) return;
    const dx = t.clientX - start.x;
    if (Math.abs(dx) > SWIPE_PX && Math.abs(dx) > Math.abs(t.clientY - start.y)) {
      if (dx < 0) next();
      else previous();
    } else showBar();
  }

  const fit = `absolute inset-0 h-full w-full ${settings.fit === "cover" ? "object-cover" : "object-contain"}`;
  const fadeIn: CSSProperties | undefined = fadeMs ? { animation: `slideshow-fade-in ${fadeMs}ms ease both` } : undefined;
  const fadeOut: CSSProperties = { animation: `slideshow-fade-out ${fadeMs}ms ease both` };
  const position = playlist.length ? `${playlist.index + 1} / ${playlist.length}` : "";
  const controls = barShown || ended;
  return (
    <div
      ref={root}
      role="dialog"
      aria-modal="true"
      aria-label="Diashow"
      data-paused={paused || undefined}
      onMouseMove={showBar}
      onClick={showBar}
      onTouchStart={onTouchStart}
      onTouchEnd={onTouchEnd}
      className={`fixed inset-0 z-[60] overflow-hidden bg-black select-none ${controls ? "" : "cursor-none"}`}
    >
      {behind && <img key={`behind-${behind.id}`} src={sourceOf(behind)} alt="" draggable={false} className={fit} style={fadeOut} />}
      {shown?.media_type === "video" ? (
        <video
          ref={video}
          key={`${shown.id}-${shownCount}`}
          src={sourceOf(shown)}
          poster={posterOf(shown)}
          aria-label={shown.title || shown.filename}
          autoPlay={!paused}
          muted={settings.muted}
          preload="auto"
          playsInline
          onPlaying={videoPlaying}
          onEnded={next}
          onError={() => skipVideo(shown)}
          onLoadedMetadata={(e) => e.currentTarget.videoWidth === 0 && skipVideo(shown)}
          className={fit}
          style={fadeIn}
        />
      ) : shown ? (
        <img
          key={shown.id}
          src={sourceOf(shown)}
          alt={shown.title || shown.filename}
          draggable={false}
          className={fit}
          style={fadeIn}
        />
      ) : (
        <p className="grid h-full place-items-center text-sm text-neutral-500">lädt …</p>
      )}
      <p className="sr-only" aria-label="Position">
        {position}
      </p>
      {shown && settings.overlay === "full" && <SlideshowInfo image={shown} position={position} mode="full" visible />}
      {shown && settings.overlay !== "full" && (
        <SlideshowInfo image={shown} position={position} mode="short" visible={infoShown} />
      )}
      {paused && !ended && (
        <p className="pointer-events-none absolute top-4 left-4 rounded bg-black/60 px-2 py-1 text-sm text-white/80">❚❚ Pause</p>
      )}
      {flash && (
        <p
          role="status"
          className="pointer-events-none absolute top-20 left-1/2 -translate-x-1/2 rounded bg-black/70 px-3 py-1.5 text-sm text-white"
        >
          {flash}
        </p>
      )}
      <SlideshowBar
        visible={controls}
        paused={paused}
        ended={ended}
        seconds={settings.seconds}
        mixed={playlist.mixed}
        fullscreen={fullscreen}
        onPrevious={previous}
        onNext={next}
        onPause={togglePause}
        onAgain={again}
        onSeconds={changeSeconds}
        onMix={toggleMixed}
        onFullscreen={toggleFullscreen}
        onVideo={canVideo ? makeVideo : undefined}
        onClose={() => close()}
        onHover={(over) => {
          overBar.current = over;
          showBar();
        }}
      />
    </div>
  );
}
