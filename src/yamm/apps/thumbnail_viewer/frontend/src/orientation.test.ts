import assert from "node:assert/strict";
import { test } from "node:test";
import { orientationOf } from "./orientation.ts";

test("the longer side decides, nearly equal sides are square", () => {
  assert.equal(orientationOf(832, 1216), "portrait");
  assert.equal(orientationOf(1216, 832), "landscape");
  assert.equal(orientationOf(1024, 1024), "square");
  assert.equal(orientationOf(1024, 1000), "square");
  assert.equal(orientationOf(1000, 1024), "square");
  assert.equal(orientationOf(1100, 1000), "landscape");
});

test("without a size there is no orientation", () => {
  assert.equal(orientationOf(null, 800), null);
  assert.equal(orientationOf(800, undefined), null);
  assert.equal(orientationOf(0, 0), null);
});
