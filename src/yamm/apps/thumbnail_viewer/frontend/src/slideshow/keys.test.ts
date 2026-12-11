import assert from "node:assert/strict";
import { test } from "node:test";
import type { KeyPress } from "../keys";
import { slideshowCommand } from "./keys.ts";

function press(key: string, mods: Partial<KeyPress> = {}): KeyPress {
  return { key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...mods };
}

test("each key of the show has its command", () => {
  const expected = {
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
  for (const [key, command] of Object.entries(expected)) assert.equal(slideshowCommand(press(key)), command, key);
});

test("Shift keeps the command (capitals, + on many layouts)", () => {
  assert.equal(slideshowCommand(press("F", { shiftKey: true })), "fullscreen");
  assert.equal(slideshowCommand(press("+", { shiftKey: true })), "longer");
});

test("keys with Ctrl, Alt or Meta stay the browser's", () => {
  for (const mod of ["ctrlKey", "metaKey", "altKey"] as const) {
    assert.equal(slideshowCommand(press("f", { [mod]: true })), null, mod);
    assert.equal(slideshowCommand(press("ArrowRight", { [mod]: true })), null, mod);
  }
});

test("metadata keys and others are no command of the show", () => {
  for (const key of ["0", "5", "r", "R", "F1", "x", "Enter", "toString", "constructor"]) {
    assert.equal(slideshowCommand(press(key)), null, key);
  }
});
