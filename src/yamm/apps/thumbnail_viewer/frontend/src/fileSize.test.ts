import assert from "node:assert/strict";
import { test } from "node:test";
import { describeSizeRange, formatSize, parseSize } from "./fileSize.ts";

const MB = 1024 ** 2;

test("a size without a unit is in megabytes", () => {
  assert.equal(parseSize("50"), 50 * MB);
  assert.equal(parseSize(" 1,5 "), 1.5 * MB);
  assert.equal(parseSize("500 KB"), 500 * 1024);
  assert.equal(parseSize("1.5gb"), 1.5 * 1024 * MB);
  assert.equal(parseSize("2g"), 2 * 1024 * MB);
  assert.equal(parseSize("100 B"), 100);
  for (const bad of ["", "viel", "-5", "5 PB", "1.000,5"]) assert.equal(parseSize(bad), null, bad);
});

test("sizes read back as typed", () => {
  for (const text of ["50 MB", "1,5 GB", "500 KB", "0 B"]) assert.equal(formatSize(parseSize(text)!), text);
});

test("a range names its open end", () => {
  assert.equal(describeSizeRange({ sizeFrom: null, sizeTo: null }), null);
  assert.equal(describeSizeRange({ sizeFrom: 50 * MB, sizeTo: null }), "≥ 50 MB");
  assert.equal(describeSizeRange({ sizeFrom: null, sizeTo: MB }), "≤ 1 MB");
  assert.equal(describeSizeRange({ sizeFrom: MB, sizeTo: 5 * MB }), "1 MB – 5 MB");
});
