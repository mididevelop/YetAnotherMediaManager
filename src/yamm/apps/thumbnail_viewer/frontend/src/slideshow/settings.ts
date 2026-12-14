/**
 * Settings of the slideshow (`specs/diashow.md` 5): a convenience per device and catalog,
 * kept in the browser's `localStorage`. Missing or failing storage means the defaults. A
 * collection may have settings of its own in the database (8); they come first.
 */
import { MAX_SECONDS, MIN_SECONDS, type VideoMode } from "./timing.ts";

export type Transition = "cut" | "fade";
export type Fit = "contain" | "cover";
export type Overlay = "off" | "short" | "full";

export interface SlideshowSettings {
  /** Display time of an image in seconds (2–60). */
  seconds: number;
  transition: Transition;
  /** Length of the cross-fade in seconds (0.2–2). */
  fadeSeconds: number;
  /** Whole image (`contain`) or filling the screen (`cover`). */
  fit: Fit;
  /** Mixed order instead of the filter's. */
  shuffle: boolean;
  /** Start again after the last image (mixed anew). */
  loop: boolean;
  overlay: Overlay;
  /** Videos play to their end, at most `videoMaxSeconds`, or are skipped. */
  video: VideoMode;
  videoMaxSeconds: number;
  muted: boolean;
  /** Ask for full screen when the show starts. */
  fullscreen: boolean;
}

export const DEFAULT_SETTINGS: Readonly<SlideshowSettings> = {
  seconds: 6,
  transition: "fade",
  fadeSeconds: 0.6,
  fit: "contain",
  shuffle: false,
  loop: true,
  overlay: "short",
  video: "end",
  videoMaxSeconds: 30,
  muted: true,
  fullscreen: true,
};

/** Longest maximum time of a video in seconds. */
export const MAX_VIDEO_SECONDS = 600;

/** The `localStorage` key of the settings for `catalog` (its database name). */
export function settingsKey(catalog: string): string {
  return `yamm.slideshow.${catalog}`;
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

function clamp(value: unknown, min: number, max: number, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? Math.min(max, Math.max(min, value)) : fallback;
}

function oneOf<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
  return allowed.includes(value as T) ? (value as T) : fallback;
}

function flag(value: unknown, fallback: boolean): boolean {
  return typeof value === "boolean" ? value : fallback;
}

/** Settings from stored JSON of any age or shape: unknown or invalid values fall back to the defaults. */
export function normalizeSettings(raw: unknown): SlideshowSettings {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const d = DEFAULT_SETTINGS;
  return {
    seconds: clamp(r.seconds, MIN_SECONDS, MAX_SECONDS, d.seconds),
    transition: oneOf(r.transition, ["cut", "fade"], d.transition),
    fadeSeconds: clamp(r.fadeSeconds, 0.2, 2, d.fadeSeconds),
    fit: oneOf(r.fit, ["contain", "cover"], d.fit),
    shuffle: flag(r.shuffle, d.shuffle),
    loop: flag(r.loop, d.loop),
    overlay: oneOf(r.overlay, ["off", "short", "full"], d.overlay),
    video: oneOf(r.video, ["end", "max", "skip"], d.video),
    videoMaxSeconds: clamp(r.videoMaxSeconds, MIN_SECONDS, MAX_VIDEO_SECONDS, d.videoMaxSeconds),
    muted: flag(r.muted, d.muted),
    fullscreen: flag(r.fullscreen, d.fullscreen),
  };
}

/** The settings stored for `catalog`, or the defaults. */
export function loadSettings(catalog: string, storage: SettingsStorage | null = browserStorage()): SlideshowSettings {
  try {
    const raw = storage?.getItem(settingsKey(catalog));
    return normalizeSettings(raw ? JSON.parse(raw) : null);
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

/** The part of a collection that matters for the settings of its show. */
export interface ShowCollection {
  kind: "filter" | "album";
  slideshow: unknown;
}

/**
 * The settings a show starts with: those of its collection, else the browser's for `catalog`.
 * An album without settings of its own plays in its order, also where the browser mixes.
 */
export function startSettings(
  catalog: string,
  collection: ShowCollection | undefined,
  storage: SettingsStorage | null = browserStorage(),
): SlideshowSettings {
  if (collection?.slideshow) return normalizeSettings(collection.slideshow);
  const settings = loadSettings(catalog, storage);
  return collection?.kind === "album" ? { ...settings, shuffle: false } : settings;
}

/**
 * Remember the `settings` of a show for `catalog`. Whether an album was mixed says nothing
 * about other shows: the browser keeps its own choice.
 */
export function rememberSettings(
  catalog: string,
  settings: SlideshowSettings,
  collection: ShowCollection | undefined,
  storage: SettingsStorage | null = browserStorage(),
): void {
  const shuffle = collection?.kind === "album" ? loadSettings(catalog, storage).shuffle : settings.shuffle;
  saveSettings(catalog, { ...settings, shuffle }, storage);
}

/** Remember `settings` for `catalog`; without storage they are just not remembered. */
export function saveSettings(
  catalog: string,
  settings: SlideshowSettings,
  storage: SettingsStorage | null = browserStorage(),
): void {
  try {
    storage?.setItem(settingsKey(catalog), JSON.stringify(settings));
  } catch {
    // storage full or disabled
  }
}

/** The overlay after `overlay` (key `I`): off, short, full, off … */
export function nextOverlay(overlay: Overlay): Overlay {
  return overlay === "off" ? "short" : overlay === "short" ? "full" : "off";
}
