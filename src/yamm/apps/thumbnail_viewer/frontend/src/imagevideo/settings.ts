/**
 * Settings of "Video aus Bildern" (`specs/bildvideo.md` 5): the last values of the dialog,
 * kept per catalog and mode in the browser's `localStorage`. Missing or failing storage means the
 * defaults. The name is never kept: it belongs to one video.
 */

/** Every image as one frame (or held a while), or each for whole seconds on a 16:9 screen. */
export type VideoMode = "sequence" | "slideshow";
/** How images of another shape go into the frame: whole on black, filling, whole on a blur. */
export type FitMode = "contain" | "cover" | "blur";
export type FrameOrder = "grid" | "name" | "date" | "flow";
/** How one image goes over into the next (with seconds per image only). */
export type Transition = "cut" | "fade";
export type VideoSize = "first" | "720" | "1080" | "2160";
/** The pace as frames per second (an animation) or as seconds per image (photos). */
export type Pace = "fps" | "seconds";

export interface ImageVideoSettings {
  mode: VideoMode;
  /** Which of `fps` and `secondsPerImage` sets the pace. */
  pace: Pace;
  /** Frames per second (1–60; a slideshow 25 or 30). */
  fps: number;
  /** How long every image stands (0.1–60 s in tenths; a slideshow 1–60 whole ones). */
  secondsPerImage: number;
  /** How often the sequence runs (1–20). */
  repeat: number;
  /** Forwards and back without showing the ends twice. */
  pingpong: boolean;
  order: FrameOrder;
  reverse: boolean;
  size: VideoSize;
  fit: FitMode;
  /** The video takes the fields and tags of the first image. */
  inherit: boolean;
  /** Cut or cross-fade between images (only with seconds per image). */
  transition: Transition;
  /** Length of a cross-fade (0.1–2 s, a slideshow from 0.2 s; at most half the time of an image). */
  fadeSeconds: number;
}

export const MIN_FPS = 1;
export const MAX_FPS = 60;
export const MAX_REPEAT = 20;
/** Videos that cross-fade run at this frame rate (the server's `FADE_FPS`). */
export const FADE_FPS = 30;
export const MIN_FADE_SECONDS = 0.1;
/** The shortest cross-fade of a slideshow. */
export const MIN_SLIDESHOW_FADE_SECONDS = 0.2;
export const MAX_FADE_SECONDS = 2;
/** Cut images held for whole or half seconds are written at this frame rate (the server's `HOLD_FPS`). */
export const HOLD_FPS = 2;
/** The same for times in tenths of a second (the server's `TENTHS_FPS`). */
export const TENTHS_FPS = 10;
export const MIN_SECONDS_PER_IMAGE = 0.1;
export const MAX_SECONDS_PER_IMAGE = 60;

/** Frame rates of a slideshow (the server's `SLIDESHOW_FPS`). */
export const SLIDESHOW_FPS: readonly number[] = [30, 25];

export const DEFAULT_SETTINGS: Readonly<ImageVideoSettings> = {
  mode: "sequence",
  pace: "fps",
  fps: 4,
  secondsPerImage: 2,
  transition: "fade",
  fadeSeconds: 0.6,
  repeat: 1,
  pingpong: false,
  order: "name",
  reverse: false,
  size: "first",
  fit: "contain",
  inherit: true,
};

/** A slideshow starts out like the one in the browser, in the order the images came. */
export const SLIDESHOW_DEFAULTS: Readonly<ImageVideoSettings> = {
  ...DEFAULT_SETTINGS,
  mode: "slideshow",
  pace: "seconds",
  fps: 30,
  secondsPerImage: 6,
  order: "grid",
  size: "1080",
};

export const ORDERS: readonly FrameOrder[] = ["name", "flow", "grid", "date"];
export const SIZES: readonly VideoSize[] = ["first", "720", "1080", "2160"];

export const FITS: readonly FitMode[] = ["contain", "cover", "blur"];

/** The `localStorage` key of the settings of a mode for `catalog` (its database name). */
export function settingsKey(catalog: string, mode: VideoMode = "sequence"): string {
  return mode === "sequence" ? `yamm.imagevideo.${catalog}` : `yamm.imagevideo.${mode}.${catalog}`;
}

/** The part of `Storage` the settings use (a fake in tests). */
export type SettingsStorage = Pick<Storage, "getItem" | "setItem">;

function browserStorage(): SettingsStorage | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null; // access itself may throw (disabled storage)
  }
}

function whole(value: unknown, min: number, max: number, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? Math.min(max, Math.max(min, Math.round(value))) : fallback;
}

/** The shortest cross-fade of a video of `mode`. */
export function minFade(mode: VideoMode): number {
  return mode === "slideshow" ? MIN_SLIDESHOW_FADE_SECONDS : MIN_FADE_SECONDS;
}

/** A time per image rounded to tenths of a second within the limits, or `fallback`. */
export function tenthSeconds(value: unknown, fallback: number): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return fallback;
  return Math.min(MAX_SECONDS_PER_IMAGE, Math.max(MIN_SECONDS_PER_IMAGE, Math.round(value * 10) / 10));
}

function oneOf<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
  return allowed.includes(value as T) ? (value as T) : fallback;
}

function flag(value: unknown, fallback: boolean): boolean {
  return typeof value === "boolean" ? value : fallback;
}

/** Settings from stored JSON of any age or shape: unknown or invalid values fall back to the mode's defaults. */
export function normalizeSettings(raw: unknown, mode: VideoMode = "sequence"): ImageVideoSettings {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const show = mode === "slideshow";
  const d = show ? SLIDESHOW_DEFAULTS : DEFAULT_SETTINGS;
  const seconds = tenthSeconds(r.secondsPerImage, d.secondsPerImage);
  return {
    mode,
    pace: show ? "seconds" : oneOf(r.pace, ["fps", "seconds"], d.pace),
    fps: show ? (SLIDESHOW_FPS.includes(r.fps as number) ? (r.fps as number) : d.fps) : whole(r.fps, MIN_FPS, MAX_FPS, d.fps),
    secondsPerImage: show ? Math.max(1, Math.round(seconds)) : seconds,
    // a slideshow runs once, forwards
    repeat: show ? 1 : whole(r.repeat, 1, MAX_REPEAT, d.repeat),
    pingpong: show ? false : flag(r.pingpong, d.pingpong),
    order: oneOf(r.order, ORDERS, d.order),
    reverse: flag(r.reverse, d.reverse),
    size: oneOf(r.size, SIZES, d.size),
    fit: show ? oneOf(r.fit, FITS, d.fit) : d.fit,
    inherit: flag(r.inherit, d.inherit),
    transition: oneOf(r.transition, ["cut", "fade"], d.transition),
    fadeSeconds:
      typeof r.fadeSeconds === "number" && Number.isFinite(r.fadeSeconds)
        ? Math.min(MAX_FADE_SECONDS, Math.max(minFade(mode), Math.round(r.fadeSeconds * 10) / 10))
        : d.fadeSeconds,
  };
}

/** The settings of `mode` stored for `catalog`, or the defaults. */
export function loadSettings(
  catalog: string,
  storage: SettingsStorage | null = browserStorage(),
  mode: VideoMode = "sequence",
): ImageVideoSettings {
  try {
    const raw = storage?.getItem(settingsKey(catalog, mode));
    return normalizeSettings(raw ? JSON.parse(raw) : null, mode);
  } catch {
    return normalizeSettings(null, mode);
  }
}

/** What a show in the browser and its video have in common (`SlideshowSettings`). */
export interface ShowLook {
  seconds: number;
  transition: Transition;
  fadeSeconds: number;
  fit: "contain" | "cover";
}

/**
 * The settings of a video that looks like the show `look`, the rest from `settings` (the
 * last slideshow video). A blurred background stays: it shows the whole image, too.
 */
export function likeShow(settings: ImageVideoSettings, look: ShowLook): ImageVideoSettings {
  return normalizeSettings(
    {
      ...settings,
      secondsPerImage: look.seconds,
      transition: look.transition,
      fadeSeconds: look.fadeSeconds,
      fit: look.fit === "contain" && settings.fit === "blur" ? "blur" : look.fit,
      order: "grid",
      reverse: false,
    },
    "slideshow",
  );
}

/** Remember `settings` for `catalog` and their mode; without storage they are just not remembered. */
export function saveSettings(
  catalog: string,
  settings: ImageVideoSettings,
  storage: SettingsStorage | null = browserStorage(),
): void {
  try {
    storage?.setItem(settingsKey(catalog, settings.mode), JSON.stringify(normalizeSettings(settings, settings.mode)));
  } catch {
    // storage full or disabled
  }
}

/** The frame rate of the video. */
export function frameRate(
  settings: Pick<ImageVideoSettings, "mode" | "pace" | "secondsPerImage" | "fps" | "transition" | "fadeSeconds">,
): number {
  if (settings.mode === "slideshow" || settings.pace !== "seconds") return settings.fps;
  if (effectiveFade(settings) !== null) return FADE_FPS;
  return Number.isInteger(settings.secondsPerImage * HOLD_FPS) ? HOLD_FPS : TENTHS_FPS;
}

/**
 * The cross-fade the server gets: at most half the time of an image, and none below the
 * shortest fade or without seconds per image (`null`: cuts).
 */
export function effectiveFade(
  settings: Pick<ImageVideoSettings, "pace" | "transition" | "fadeSeconds" | "secondsPerImage">,
): number | null {
  if (settings.pace !== "seconds" || settings.transition !== "fade") return null;
  const fade = Math.min(settings.fadeSeconds, settings.secondsPerImage / 2);
  // down to tenths: rounding up could exceed half the time of an image
  const tenths = Math.floor(fade * 10 + 1e-9) / 10;
  return tenths >= MIN_FADE_SECONDS ? tenths : null;
}

/** How many equal frames every image gets (more than one only with seconds per image). */
export function holdFrames(
  settings: Pick<ImageVideoSettings, "mode" | "pace" | "secondsPerImage" | "fps" | "transition" | "fadeSeconds">,
): number {
  if (settings.pace !== "seconds") return 1;
  return Math.round(settings.secondsPerImage * frameRate(settings));
}

/** Frames of a sequence of `images` images, as the server counts them (`frame_order`). */
export function frameCount(
  images: number,
  settings: Pick<
    ImageVideoSettings,
    "mode" | "repeat" | "pingpong" | "pace" | "secondsPerImage" | "fps" | "transition" | "fadeSeconds"
  >,
): number {
  if (images < 1) return 0;
  const run = settings.pingpong ? Math.max(1, 2 * images - 2) : images;
  return run * holdFrames(settings) * settings.repeat;
}

/** A length in seconds as people read it: "0,5 s", "12 s", "1:05 min". */
export function formatLength(seconds: number): string {
  if (seconds < 10) return `${seconds.toLocaleString("de-DE", { maximumFractionDigits: 1 })} s`;
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")} min`;
}
