import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DEFAULT_SETTINGS,
  loadSettings,
  nextOverlay,
  normalizeSettings,
  rememberSettings,
  saveSettings,
  settingsKey,
  startSettings,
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
  saveSettings("yamm_privat", { ...DEFAULT_SETTINGS, seconds: 15, shuffle: true }, storage);
  assert.ok(storage.data.has(settingsKey("yamm_privat")));
  assert.equal(loadSettings("yamm_privat", storage).seconds, 15);
  assert.equal(loadSettings("yamm_privat", storage).shuffle, true);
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

test("invalid values are clamped or replaced by the defaults", () => {
  const s = normalizeSettings({
    seconds: 500,
    fadeSeconds: 0,
    transition: "spin",
    fit: "cover",
    loop: "yes",
    overlay: "full",
    video: "max",
    videoMaxSeconds: -3,
    unknown: 1,
  });
  assert.equal(s.seconds, 60);
  assert.equal(s.fadeSeconds, 0.2);
  assert.equal(s.transition, "fade");
  assert.equal(s.fit, "cover");
  assert.equal(s.loop, true);
  assert.equal(s.overlay, "full");
  assert.equal(s.video, "max");
  assert.equal(s.videoMaxSeconds, 2);
  assert.ok(!("unknown" in s));
  assert.deepEqual(normalizeSettings("6"), DEFAULT_SETTINGS);
});

test("the key I walks through the overlays", () => {
  assert.equal(nextOverlay("off"), "short");
  assert.equal(nextOverlay("short"), "full");
  assert.equal(nextOverlay("full"), "off");
});

test("the settings of a collection come before those of the browser", () => {
  const storage = memory();
  saveSettings("yamm", { ...DEFAULT_SETTINGS, seconds: 10, loop: false }, storage);
  assert.equal(startSettings("yamm", undefined, storage).seconds, 10);
  assert.equal(startSettings("yamm", { kind: "filter", slideshow: null }, storage).seconds, 10);
  const own = startSettings("yamm", { kind: "filter", slideshow: { seconds: 4, fit: "stretch" } }, storage);
  // never mixed with the browser's: what is missing or invalid gets the defaults
  assert.deepEqual(own, { ...DEFAULT_SETTINGS, seconds: 4 });
});

test("an album is not mixed unless its own settings say so", () => {
  const storage = memory();
  saveSettings("yamm", { ...DEFAULT_SETTINGS, seconds: 10, shuffle: true }, storage);
  const start = startSettings("yamm", { kind: "album", slideshow: null }, storage);
  assert.deepEqual([start.seconds, start.shuffle], [10, false]);
  assert.equal(startSettings("yamm", { kind: "filter", slideshow: null }, storage).shuffle, true);
  assert.equal(startSettings("yamm", { kind: "album", slideshow: { shuffle: true } }, storage).shuffle, true);

  // what is changed during the show is remembered, but not that the album was not mixed
  rememberSettings("yamm", { ...start, seconds: 20 }, { kind: "album", slideshow: null }, storage);
  const after = loadSettings("yamm", storage);
  assert.deepEqual([after.seconds, after.shuffle], [20, true]);
  rememberSettings("yamm", { ...after, shuffle: false }, undefined, storage);
  assert.equal(loadSettings("yamm", storage).shuffle, false);
});
