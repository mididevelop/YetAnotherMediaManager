import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DEFAULT_SETTINGS,
  effectiveFade,
  formatLength,
  frameCount,
  frameRate,
  holdFrames,
  likeShow,
  loadSettings,
  normalizeSettings,
  saveSettings,
  settingsKey,
  SLIDESHOW_DEFAULTS,
  tenthSeconds,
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
  const fps = { mode: "sequence", pace: "fps", secondsPerImage: 2, fps: 4, transition: "fade", fadeSeconds: 0.6 } as const;
  assert.equal(frameCount(0, { ...fps, repeat: 3, pingpong: true }), 0);
  assert.equal(frameCount(4, { ...fps, repeat: 1, pingpong: false }), 4);
  assert.equal(frameCount(3, { ...fps, repeat: 2, pingpong: false }), 6);
  assert.equal(frameCount(4, { ...fps, repeat: 1, pingpong: true }), 6); // a b c d c b
  assert.equal(frameCount(3, { ...fps, repeat: 2, pingpong: true }), 8);
  assert.equal(frameCount(2, { ...fps, repeat: 1, pingpong: true }), 2);
  assert.equal(frameCount(1, { ...fps, repeat: 1, pingpong: true }), 1);
});

test("seconds per image hold every image at 2 fps", () => {
  const seconds = { mode: "sequence", pace: "seconds", secondsPerImage: 1.5, fps: 30, transition: "cut", fadeSeconds: 0.6 } as const;
  assert.equal(frameRate(seconds), 2);
  assert.equal(holdFrames(seconds), 3);
  assert.equal(frameCount(3, { ...seconds, repeat: 2, pingpong: false }), 18);
  assert.equal(frameRate({ ...seconds, pace: "fps", transition: "fade" }), 30);
  assert.equal(holdFrames({ ...seconds, pace: "fps" }), 1);
});

test("times in tenths of a second are held at 10 fps", () => {
  const short = { mode: "sequence", pace: "seconds", secondsPerImage: 0.3, fps: 4, transition: "cut", fadeSeconds: 0.6 } as const;
  assert.equal(frameRate(short), 10);
  assert.equal(holdFrames(short), 3);
  assert.equal(holdFrames({ ...short, secondsPerImage: 0.1 }), 1);
  const fading = { ...short, transition: "fade" } as const;
  assert.equal(effectiveFade(fading), 0.1);
  assert.equal(holdFrames(fading), 9);
  assert.equal(effectiveFade({ ...fading, secondsPerImage: 0.2 }), 0.1);
  // too short for a fade: a cut, at the rate of cuts
  assert.equal(effectiveFade({ ...fading, secondsPerImage: 0.1 }), null);
  assert.equal(frameRate({ ...fading, secondsPerImage: 0.1 }), 10);
});

test("cross-fading images run at 30 fps, the fade fits into half an image", () => {
  const fading = { mode: "sequence", pace: "seconds", secondsPerImage: 2, fps: 4, transition: "fade", fadeSeconds: 0.6 } as const;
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
  assert.equal(normalizeSettings({ fadeSeconds: 0 }).fadeSeconds, 0.1);
  assert.equal(normalizeSettings({ fadeSeconds: 0 }, "slideshow").fadeSeconds, 0.2);
  assert.equal(normalizeSettings({ transition: "wipe" }).transition, "fade");
  assert.equal(normalizeSettings({ order: "flow" }).order, "flow");
});

test("the pace defaults to 4 frames per second, seconds per image are kept in tenths", () => {
  assert.equal(DEFAULT_SETTINGS.fps, 4);
  assert.equal(DEFAULT_SETTINGS.pace, "fps");
  assert.equal(normalizeSettings({ mode: "sequence", pace: "seconds", secondsPerImage: 2.34 }).secondsPerImage, 2.3);
  assert.equal(normalizeSettings({ secondsPerImage: 0.01 }).secondsPerImage, 0.1);
  assert.equal(normalizeSettings({ secondsPerImage: 90 }).secondsPerImage, 60);
  assert.equal(normalizeSettings({ mode: "sequence", pace: "minutes" }).pace, "fps");
  assert.equal(tenthSeconds("3", 2), 2);
});

test("lengths read naturally", () => {
  assert.equal(formatLength(0.5), "0,5 s");
  assert.equal(formatLength(12.4), "12 s");
  assert.equal(formatLength(65), "1:05 min");
});

test("sequences and slideshows keep their own settings", () => {
  const storage = memory();
  assert.equal(settingsKey("yamm"), "yamm.imagevideo.yamm"); // as before slideshows came
  saveSettings("yamm", { ...SLIDESHOW_DEFAULTS, secondsPerImage: 9, fit: "blur" }, storage);
  const show = loadSettings("yamm", storage, "slideshow");
  assert.deepEqual([show.mode, show.secondsPerImage, show.fit], ["slideshow", 9, "blur"]);
  assert.deepEqual(loadSettings("yamm", storage), DEFAULT_SETTINGS);
  assert.deepEqual(loadSettings("other", storage, "slideshow"), SLIDESHOW_DEFAULTS);
});

test("a slideshow has whole seconds, 25 or 30 fps and runs once", () => {
  const s = normalizeSettings({ pace: "fps", fps: 24, secondsPerImage: 0.5, repeat: 4, pingpong: true }, "slideshow");
  assert.deepEqual([s.pace, s.fps, s.secondsPerImage, s.repeat, s.pingpong], ["seconds", 30, 1, 1, false]);
  assert.equal(normalizeSettings({ fps: 25 }, "slideshow").fps, 25);
  assert.equal(normalizeSettings({ fit: "cover" }).fit, "contain"); // a sequence always shows the whole image
  assert.equal(frameRate({ ...s, fps: 25, transition: "cut" }), 25);
  assert.equal(frameCount(3, { ...s, fps: 25, secondsPerImage: 2, transition: "cut" }), 150);
});

test("a video takes the look of the show", () => {
  const look = { seconds: 8, transition: "cut", fadeSeconds: 0.4, fit: "cover" } as const;
  const last = { ...SLIDESHOW_DEFAULTS, size: "2160", order: "name", reverse: true, fit: "blur" } as const;
  const video = likeShow(last, look);
  assert.deepEqual(
    [video.mode, video.secondsPerImage, video.transition, video.fit, video.size, video.order, video.reverse],
    ["slideshow", 8, "cut", "cover", "2160", "grid", false],
  );
  assert.equal(likeShow(last, { ...look, fit: "contain" }).fit, "blur"); // the whole image, too
  assert.equal(likeShow({ ...last, fit: "cover" }, { ...look, fit: "contain" }).fit, "contain");
  assert.equal(likeShow(last, { ...look, seconds: 2.5 }).secondsPerImage, 3);
});
