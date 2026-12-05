import assert from "node:assert/strict";
import { test } from "node:test";
import {
  pauseClock,
  remainingMs,
  resumeClock,
  startClock,
  stepSeconds,
  STEPS,
  transitionMs,
  videoDurationMs,
  withDuration,
} from "./timing.ts";

test("the clock counts from the moment the image is visible", () => {
  const clock = startClock(6000, 1000);
  assert.equal(remainingMs(clock, 1000), 6000);
  assert.equal(remainingMs(clock, 4000), 3000);
  assert.equal(remainingMs(clock, 9000), 0);
});

test("pausing keeps the time shown so far", () => {
  let clock = startClock(6000, 0);
  clock = pauseClock(clock, 2000);
  assert.equal(remainingMs(clock, 100_000), 4000); // a paused clock stands still
  clock = resumeClock(clock, 100_000);
  assert.equal(remainingMs(clock, 101_000), 3000);
  assert.deepEqual(pauseClock(pauseClock(clock, 101_000), 105_000), pauseClock(clock, 101_000));
});

test("a clock started paused does not run", () => {
  const clock = startClock(6000, 0, true);
  assert.equal(remainingMs(clock, 50_000), 6000);
});

test("a new display time counts the time shown", () => {
  const clock = withDuration(startClock(6000, 0), 10_000);
  assert.equal(remainingMs(clock, 4000), 6000);
  assert.equal(remainingMs(withDuration(startClock(8000, 0), 2000), 5000), 0);
});

test("plus and minus walk the steps and stop at the ends", () => {
  assert.equal(stepSeconds(6, 1), 8);
  assert.equal(stepSeconds(6, -1), 4);
  assert.equal(stepSeconds(60, 1), 60);
  assert.equal(stepSeconds(2, -1), 2);
  assert.equal(stepSeconds(7, 1), 8); // between two steps
  assert.equal(stepSeconds(7, -1), 6);
  let s: number = STEPS[0];
  const up = [s];
  while (s < 60) up.push((s = stepSeconds(s, 1)));
  assert.deepEqual(up, [...STEPS]);
});

test("videos run to their end or at most the maximum", () => {
  assert.equal(videoDurationMs("end", 30), Infinity);
  assert.equal(remainingMs(startClock(videoDurationMs("end", 30), 0), 1e9), Infinity);
  assert.equal(videoDurationMs("max", 30), 30_000);
});

test("the cross-fade is left out for a cut, the first image and reduced motion", () => {
  const plain = { first: false, reducedMotion: false };
  assert.equal(transitionMs("fade", 0.6, plain), 600);
  assert.equal(transitionMs("cut", 0.6, plain), 0);
  assert.equal(transitionMs("fade", 0.6, { first: true, reducedMotion: false }), 0);
  assert.equal(transitionMs("fade", 0.6, { first: false, reducedMotion: true }), 0);
});

test("the clock of a faded image starts after the fade", () => {
  // the player adds the fade to the display time: the image is fully visible for 6 s
  const clock = startClock(6000 + transitionMs("fade", 0.6, { first: false, reducedMotion: false }), 0);
  assert.equal(remainingMs(clock, 600), 6000);
});
