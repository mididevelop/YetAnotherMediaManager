import assert from "node:assert/strict";
import { test } from "node:test";
import type { CatalogImage } from "./types";
import { upscalesAsVideo, videoTarget } from "./videoTarget.ts";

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

test("videos and GIFs go to Video2X, also a GIF that shows its WebP", () => {
  const image = (over: Partial<CatalogImage>) =>
    ({ media_type: "image", filename: "a.png", original: null, ...over }) as CatalogImage;
  assert.equal(upscalesAsVideo(image({ media_type: "video", filename: "c.mp4" })), true);
  assert.equal(upscalesAsVideo(image({ filename: "anim.GIF" })), true);
  const original = { filename: "anim.gif" } as CatalogImage["original"];
  assert.equal(upscalesAsVideo(image({ filename: "anim_x4.webp", original })), true);
  assert.equal(upscalesAsVideo(image({ filename: "a.png" })), false);
});

test("a smaller side for very small videos", () => {
  assert.deepEqual(videoTarget(310, 174, 640), { factor: 4, width: 640, height: 360 });
  assert.deepEqual(videoTarget(320, 180, 640), { factor: 2, width: 640, height: 360 });
  assert.equal(videoTarget(640, 360, 640), null);
});
