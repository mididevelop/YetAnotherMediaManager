import assert from "node:assert/strict";
import { test } from "node:test";
import { videoTarget } from "./videoTarget.ts";

test("the long side becomes 1280 with the smallest factor", () => {
  assert.deepEqual(videoTarget(640, 360, 1280), { factor: 2, width: 1280, height: 720 });
  assert.deepEqual(videoTarget(500, 281, 1280), { factor: 4, width: 1280, height: 720 });
  assert.deepEqual(videoTarget(854, 480, 1280), { factor: 2, width: 1280, height: 720 });
  assert.deepEqual(videoTarget(360, 640, 1280), { factor: 2, width: 720, height: 1280 });
  assert.deepEqual(videoTarget(300, 200, 1280), { factor: 4, width: 1200, height: 800 });
});

test("large videos stay as they are", () => {
  assert.equal(videoTarget(1280, 720, 1280), null);
  assert.equal(videoTarget(1080, 1920, 1280), null);
  assert.equal(videoTarget(0, 10, 1280), null);
});
