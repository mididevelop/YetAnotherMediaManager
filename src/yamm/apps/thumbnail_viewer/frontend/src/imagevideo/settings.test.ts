import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DEFAULT_SETTINGS,
  formatLength,
  frameCount,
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
  assert.equal(frameCount(0, { repeat: 3, pingpong: true }), 0);
  assert.equal(frameCount(4, { repeat: 1, pingpong: false }), 4);
  assert.equal(frameCount(3, { repeat: 2, pingpong: false }), 6);
  assert.equal(frameCount(4, { repeat: 1, pingpong: true }), 6); // a b c d c b
  assert.equal(frameCount(3, { repeat: 2, pingpong: true }), 8);
  assert.equal(frameCount(2, { repeat: 1, pingpong: true }), 2);
  assert.equal(frameCount(1, { repeat: 1, pingpong: true }), 1);
});

test("lengths read naturally", () => {
  assert.equal(formatLength(0.5), "0,5 s");
  assert.equal(formatLength(12.4), "12 s");
  assert.equal(formatLength(65), "1:05 min");
});
