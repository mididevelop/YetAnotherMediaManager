/**
 * Clock of the slideshow (`specs/diashow.md` 4.4), free of React and the DOM.
 *
 * The clock of an image starts once the image is *visible* (decoded, transition done), so a
 * slow image does not shorten its time on screen. Pausing keeps the time already shown.
 */

/** Display times offered by `+` / `−`, in seconds. */
export const STEPS = [2, 3, 4, 6, 8, 10, 15, 20, 30, 60] as const;
export const MIN_SECONDS = STEPS[0];
export const MAX_SECONDS = STEPS[STEPS.length - 1];

/** How long a show waits for the next image to decode before it skips it. */
export const LOAD_TIMEOUT_MS = 10_000;

/** The display time one step longer (`+1`) or shorter (`-1`) than `seconds`. */
export function stepSeconds(seconds: number, direction: 1 | -1): number {
  if (direction > 0) return STEPS.find((s) => s > seconds) ?? MAX_SECONDS;
  return [...STEPS].reverse().find((s) => s < seconds) ?? MIN_SECONDS;
}

/** The time of one image: `durationMs` (`Infinity`: no timer), shown `elapsedMs` so far. */
export interface Clock {
  readonly durationMs: number;
  readonly elapsedMs: number;
  /** When the clock last started running (`null`: paused). */
  readonly runningSince: number | null;
}

/** A clock for an image that became visible at `now`. */
export function startClock(durationMs: number, now: number, paused = false): Clock {
  return { durationMs, elapsedMs: 0, runningSince: paused ? null : now };
}

/** Stop the clock, keeping the time shown so far. */
export function pauseClock(clock: Clock, now: number): Clock {
  if (clock.runningSince === null) return clock;
  return { ...clock, elapsedMs: clock.elapsedMs + (now - clock.runningSince), runningSince: null };
}

/** Let a paused clock run again. */
export function resumeClock(clock: Clock, now: number): Clock {
  return clock.runningSince === null ? { ...clock, runningSince: now } : clock;
}

/** Another display time for the shown image; the time already shown counts. */
export function withDuration(clock: Clock, durationMs: number): Clock {
  return { ...clock, durationMs };
}

/** Time left until the next image (`Infinity`: waits for something else, e.g. a video's end). */
export function remainingMs(clock: Clock, now: number): number {
  const running = clock.runningSince === null ? 0 : now - clock.runningSince;
  return Math.max(0, clock.durationMs - clock.elapsedMs - running);
}

/** How a show treats videos (settings, 4.4). */
export type VideoMode = "end" | "max" | "skip";

/**
 * Display time of a video: until it ends (`Infinity`, the `ended` event moves on), or at
 * most `maxSeconds` (shorter videos end before).
 */
export function videoDurationMs(mode: Exclude<VideoMode, "skip">, maxSeconds: number): number {
  return mode === "end" ? Infinity : maxSeconds * 1000;
}

/**
 * Length of the change to the next image: a cross-fade of `fadeSeconds`, nothing for a
 * cut, for the first image of a show and where the system asks for reduced motion.
 */
export function transitionMs(
  transition: "cut" | "fade",
  fadeSeconds: number,
  options: { first: boolean; reducedMotion: boolean },
): number {
  if (transition === "cut" || options.first || options.reducedMotion) return 0;
  return Math.round(fadeSeconds * 1000);
}
