import assert from "node:assert/strict";
import { test } from "node:test";
import { captionDuration, gpuSeconds } from "./captionEstimate.ts";

test("the GPU takes longer for larger images", () => {
  assert.equal(gpuSeconds(300), 1.5);
  assert.equal(gpuSeconds(448), 1.5);
  assert.equal(gpuSeconds(608), 2.75);
  assert.equal(gpuSeconds(768), 4);
  assert.equal(gpuSeconds(1024), 11);
  assert.equal(gpuSeconds(2048), 44);
});

test("the duration names image and whole run", () => {
  assert.equal(captionDuration(100, 768, true), "etwa 4 s pro Bild (ca. 7 min)");
  assert.equal(captionDuration(1000, 768, true), "etwa 4 s pro Bild (ca. 1 h 7 min)");
  assert.equal(captionDuration(3, 448, false), "etwa 20 s pro Bild (ca. 1 min)");
  assert.equal(captionDuration(6, 768, false), "mindestens 20 s pro Bild (mindestens 2 min)");
});
