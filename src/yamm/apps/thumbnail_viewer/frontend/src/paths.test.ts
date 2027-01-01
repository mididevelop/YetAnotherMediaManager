import assert from "node:assert/strict";
import { test } from "node:test";
import { windowsPath } from "./paths.ts";

test("a path on a mounted Windows drive has a Windows form", () => {
  assert.equal(windowsPath("/mnt/f/Bilder/a b.png"), "F:\\Bilder\\a b.png");
  assert.equal(windowsPath("/mnt/c"), "C:\\");
});

test("other paths have none", () => {
  assert.equal(windowsPath("/home/x/a.png"), null);
  assert.equal(windowsPath("/mnt/data/a.png"), null);
  assert.equal(windowsPath("/srv/mnt/f/a.png"), null);
});
