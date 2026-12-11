/**
 * The keys of the slideshow (`specs/diashow.md`), free of React and the DOM.
 *
 * Stars, reject and color labels (`editForKey`) are not commands of the show: they edit
 * the image shown.
 */

import type { KeyPress } from "../keys";

/** What a key does in the show. */
export type SlideshowCommand =
  | "pause"
  | "next"
  | "previous"
  | "first"
  | "last"
  | "longer"
  | "shorter"
  | "fullscreen"
  | "mixed"
  | "overlay"
  | "close";

const COMMANDS: Record<string, SlideshowCommand> = {
  " ": "pause",
  ArrowRight: "next",
  ArrowLeft: "previous",
  Home: "first",
  End: "last",
  "+": "longer",
  "-": "shorter",
  f: "fullscreen",
  F: "fullscreen",
  m: "mixed",
  M: "mixed",
  i: "overlay",
  I: "overlay",
  Escape: "close",
};

/** The command of a key; `null`: none (keys with Ctrl, Alt or Meta stay the browser's). */
export function slideshowCommand(event: KeyPress): SlideshowCommand | null {
  if (event.ctrlKey || event.metaKey || event.altKey) return null;
  return Object.hasOwn(COMMANDS, event.key) ? COMMANDS[event.key] : null;
}
