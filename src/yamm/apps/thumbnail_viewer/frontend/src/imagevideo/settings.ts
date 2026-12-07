/**
 * Settings of "Video aus Bildern" (`specs/bildvideo.md` 5): the last values of the dialog,
 * kept per catalog in the browser's `localStorage`. Missing or failing storage means the
 * defaults. The name is never kept: it belongs to one video.
 */

export type FrameOrder = "grid" | "name" | "date";
export type VideoSize = "first" | "720" | "1080" | "2160";

export interface ImageVideoSettings {
  /** Frames per second (1–60). */
  fps: number;
  /** How often the sequence runs (1–20). */
  repeat: number;
  /** Forwards and back without showing the ends twice. */
  pingpong: boolean;
  order: FrameOrder;
  reverse: boolean;
  size: VideoSize;
  /** The video takes the fields and tags of the first image. */
  inherit: boolean;
}

export const MIN_FPS = 1;
export const MAX_FPS = 60;
export const MAX_REPEAT = 20;

export const DEFAULT_SETTINGS: Readonly<ImageVideoSettings> = {
  fps: 12,
  repeat: 1,
  pingpong: false,
  order: "name",
  reverse: false,
  size: "first",
  inherit: true,
};

export const ORDERS: readonly FrameOrder[] = ["name", "grid", "date"];
export const SIZES: readonly VideoSize[] = ["first", "720", "1080", "2160"];

/** The `localStorage` key of the settings for `catalog` (its database name). */
export function settingsKey(catalog: string): string {
  return `yamm.imagevideo.${catalog}`;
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

function oneOf<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
  return allowed.includes(value as T) ? (value as T) : fallback;
}

function flag(value: unknown, fallback: boolean): boolean {
  return typeof value === "boolean" ? value : fallback;
}

/** Settings from stored JSON of any age or shape: unknown or invalid values fall back to the defaults. */
export function normalizeSettings(raw: unknown): ImageVideoSettings {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const d = DEFAULT_SETTINGS;
  return {
    fps: whole(r.fps, MIN_FPS, MAX_FPS, d.fps),
    repeat: whole(r.repeat, 1, MAX_REPEAT, d.repeat),
    pingpong: flag(r.pingpong, d.pingpong),
    order: oneOf(r.order, ORDERS, d.order),
    reverse: flag(r.reverse, d.reverse),
    size: oneOf(r.size, SIZES, d.size),
    inherit: flag(r.inherit, d.inherit),
  };
}

/** The settings stored for `catalog`, or the defaults. */
export function loadSettings(catalog: string, storage: SettingsStorage | null = browserStorage()): ImageVideoSettings {
  try {
    const raw = storage?.getItem(settingsKey(catalog));
    return normalizeSettings(raw ? JSON.parse(raw) : null);
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

/** Remember `settings` for `catalog`; without storage they are just not remembered. */
export function saveSettings(
  catalog: string,
  settings: ImageVideoSettings,
  storage: SettingsStorage | null = browserStorage(),
): void {
  try {
    storage?.setItem(settingsKey(catalog), JSON.stringify(normalizeSettings(settings)));
  } catch {
    // storage full or disabled
  }
}

/** Frames of a sequence of `images` images, as the server counts them (`frame_order`). */
export function frameCount(images: number, settings: Pick<ImageVideoSettings, "repeat" | "pingpong">): number {
  if (images < 1) return 0;
  const run = settings.pingpong ? Math.max(1, 2 * images - 2) : images;
  return run * settings.repeat;
}

/** A length in seconds as people read it: "0,5 s", "12 s", "1:05 min". */
export function formatLength(seconds: number): string {
  if (seconds < 10) return `${seconds.toLocaleString("de-DE", { maximumFractionDigits: 1 })} s`;
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")} min`;
}
