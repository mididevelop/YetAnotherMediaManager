import assert from "node:assert/strict";
import { test } from "node:test";
import { moveItem } from "./order.ts";

test("an entry moves up and down by one", () => {
  assert.deepEqual(moveItem(["a", "b", "c"], 2, 1), ["a", "c", "b"]);
  assert.deepEqual(moveItem(["a", "b", "c"], 0, 1), ["b", "a", "c"]);
});

test("an entry is dropped anywhere", () => {
  assert.deepEqual(moveItem(["a", "b", "c", "d"], 3, 0), ["d", "a", "b", "c"]);
  assert.deepEqual(moveItem(["a", "b", "c", "d"], 0, 3), ["b", "c", "d", "a"]);
});

test("positions outside the list are clamped or ignored", () => {
  assert.deepEqual(moveItem(["a", "b"], 0, 9), ["b", "a"]);
  assert.deepEqual(moveItem(["a", "b"], 1, -3), ["b", "a"]);
  assert.deepEqual(moveItem(["a", "b"], 5, 0), ["a", "b"]);
});

test("the list itself is not changed", () => {
  const list = ["a", "b"];
  moveItem(list, 0, 1);
  assert.deepEqual(list, ["a", "b"]);
});
