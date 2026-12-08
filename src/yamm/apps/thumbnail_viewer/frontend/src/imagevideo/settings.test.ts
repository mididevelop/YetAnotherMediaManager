import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DEFAULT_SETTINGS,
  effectiveFade,
  formatLength,
  frameCount,
  frameRate,
  halfSeconds,
  holdFrames,
  loadSettings,
  normalizeSettings,
  saveSettings,
  settingsKey,
  type SettingsStorage,
} from "./settings.ts";

function memory(): SettingsStorage & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => void data.set(k, v) };
}

test("without stored settings the defaults apply", () => {
  assert.deepEqual(loadSettings("yamm", memory()), DEFAULT_SETTINGS);
  assert.deepEqual(loadSettings("yamm", null), DEFAULT_SETTINGS);
});

test("settings are kept per catalog", () => {
  const storage = memory();
  saveSettings("yamm_privat", { ...DEFAULT_SETTINGS, fps: 24, pingpong: true }, storage);
  assert.ok(storage.data.has(settingsKey("yamm_privat")));
  assert.equal(loadSettings("yamm_privat", storage).fps, 24);
  assert.equal(loadSettings("yamm_privat", storage).pingpong, true);
  assert.deepEqual(loadSettings("yamm", storage), DEFAULT_SETTINGS);
});

test("broken or failing storage falls back to the defaults", () => {
  const storage = memory();
  storage.data.set(settingsKey("yamm"), "{not json");
  assert.deepEqual(loadSettings("yamm", storage), DEFAULT_SETTINGS);
  const failing: SettingsStorage = {
    getItem: () => {
      throw new Error("denied");
    },
    setItem: () => {
      throw new Error("full");
    },
  };
  assert.deepEqual(loadSettings("yamm", failing), DEFAULT_SETTINGS);
  saveSettings("yamm", DEFAULT_SETTINGS, failing); // does not throw
});

test("invalid values are clamped or replaced", () => {
  const s = normalizeSettings({ fps: 500, repeat: 0, order: "manual", size: "999", inherit: "yes", reverse: true });
  assert.equal(s.fps, 60);
  assert.equal(s.repeat, 1);
  assert.equal(s.order, "name"); // sorting by hand is never remembered
  assert.equal(s.size, "first");
  assert.equal(s.inherit, true);
  assert.equal(s.reverse, true);
  assert.equal(normalizeSettings({ fps: 12.6 }).fps, 13);
});

test("frames are counted as the server orders them", () => {
  const fps = { pace: "fps", secondsPerImage: 2, fps: 4, transition: "fade", fadeSeconds: 0.6 } as const;
  assert.equal(frameCount(0, { ...fps, repeat: 3, pingpong: true }), 0);
  assert.equal(frameCount(4, { ...fps, repeat: 1, pingpong: false }), 4);
  assert.equal(frameCount(3, { ...fps, repeat: 2, pingpong: false }), 6);
  assert.equal(frameCount(4, { ...fps, repeat: 1, pingpong: true }), 6); // a b c d c b
  assert.equal(frameCount(3, { ...fps, repeat: 2, pingpong: true }), 8);
  assert.equal(frameCount(2, { ...fps, repeat: 1, pingpong: true }), 2);
  assert.equal(frameCount(1, { ...fps, repeat: 1, pingpong: true }), 1);
});

test("seconds per image hold every image at 2 fps", () => {
  const seconds = { pace: "seconds", secondsPerImage: 1.5, fps: 30, transition: "cut", fadeSeconds: 0.6 } as const;
  assert.equal(frameRate(seconds), 2);
  assert.equal(holdFrames(seconds), 3);
  assert.equal(frameCount(3, { ...seconds, repeat: 2, pingpong: false }), 18);
  assert.equal(frameRate({ pace: "fps", fps: 30, transition: "fade" }), 30);
  assert.equal(holdFrames({ ...seconds, pace: "fps" }), 1);
});

test("cross-fading images run at 30 fps, the fade fits into half an image", () => {
  const fading = { pace: "seconds", secondsPerImage: 2, fps: 4, transition: "fade", fadeSeconds: 0.6 } as const;
  assert.equal(frameRate(fading), 30);
  assert.equal(holdFrames(fading), 60);
  assert.equal(frameCount(3, { ...fading, repeat: 1, pingpong: false }), 180); // fades overlap
  assert.equal(holdFrames({ ...fading, secondsPerImage: 2.5 }), 75);
  assert.equal(effectiveFade(fading), 0.6);
  assert.equal(effectiveFade({ ...fading, fadeSeconds: 2 }), 1); // half of 2 s
  assert.equal(effectiveFade({ ...fading, secondsPerImage: 0.5 }), 0.2); // 0.25 down to tenths
  assert.equal(effectiveFade({ ...fading, secondsPerImage: 0.5, fadeSeconds: 0.2 }), 0.2);
  assert.equal(effectiveFade({ ...fading, secondsPerImage: 2.5, fadeSeconds: 1.5 }), 1.2); // not 1.3 > 1.25
  assert.equal(effectiveFade({ ...fading, transition: "cut" }), null);
  assert.equal(effectiveFade({ ...fading, pace: "fps" }), null);
});

test("fades are kept in tenths of a second, flowing order is remembered", () => {
  assert.equal(DEFAULT_SETTINGS.transition, "fade");
  assert.equal(normalizeSettings({ fadeSeconds: 0.66 }).fadeSeconds, 0.7);
  assert.equal(normalizeSettings({ fadeSeconds: 9 }).fadeSeconds, 2);
  assert.equal(normalizeSettings({ transition: "wipe" }).transition, "fade");
  assert.equal(normalizeSettings({ order: "flow" }).order, "flow");
});

test("the pace defaults to 4 frames per second, seconds per image are kept in half seconds", () => {
  assert.equal(DEFAULT_SETTINGS.fps, 4);
  assert.equal(DEFAULT_SETTINGS.pace, "fps");
  assert.equal(normalizeSettings({ pace: "seconds", secondsPerImage: 2.3 }).secondsPerImage, 2.5);
  assert.equal(normalizeSettings({ secondsPerImage: 0.1 }).secondsPerImage, 0.5);
  assert.equal(normalizeSettings({ secondsPerImage: 90 }).secondsPerImage, 60);
  assert.equal(normalizeSettings({ pace: "minutes" }).pace, "fps");
  assert.equal(halfSeconds("3", 2), 2);
});

test("lengths read naturally", () => {
  assert.equal(formatLength(0.5), "0,5 s");
  assert.equal(formatLength(12.4), "12 s");
  assert.equal(formatLength(65), "1:05 min");
});
