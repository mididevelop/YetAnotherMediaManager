import assert from "node:assert/strict";
import { test } from "node:test";
import { placeMenu } from "./contextMenu.ts";

test("the menu opens right of and below the pointer", () => {
  assert.deepEqual(placeMenu(100, 50, 200, 300, 1000, 800), { left: 100, top: 50 });
});

test("near an edge it opens on the other side of the pointer", () => {
  assert.deepEqual(placeMenu(900, 700, 200, 300, 1000, 800), { left: 700, top: 400 });
  assert.deepEqual(placeMenu(100, 700, 200, 300, 1000, 800), { left: 100, top: 400 });
});

test("where neither side has room it lies at the edge", () => {
  assert.deepEqual(placeMenu(100, 300, 200, 700, 1000, 800), { left: 100, top: 96 });
  assert.deepEqual(placeMenu(100, 300, 200, 900, 1000, 800), { left: 100, top: 4 });
});
