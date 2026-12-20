import assert from "node:assert/strict";
import { test } from "node:test";
import { formatCount, formatMegabytes, plural } from "../../../../shared/frontend/src/format.ts";

test("counts get German digit grouping, missing values count as 0", () => {
  assert.equal(formatCount(1204), "1.204");
  assert.equal(formatCount(0.25), "0,25");
  assert.equal(formatCount(undefined), "0");
  assert.equal(formatCount(null), "0");
  assert.equal(formatCount("17"), "17");
});

test("a count takes the noun of one or of many", () => {
  assert.equal(plural(1, "Bild", "Bilder"), "1 Bild");
  assert.equal(plural(0, "Bild", "Bilder"), "0 Bilder");
  assert.equal(plural(2500, "Datei", "Dateien"), "2.500 Dateien");
});

test("megabytes with one decimal place", () => {
  assert.equal(formatMegabytes(2 ** 20), "1 MB");
  assert.equal(formatMegabytes(1.25 * 2 ** 20), "1,3 MB");
  assert.equal(formatMegabytes(undefined), "0 MB");
});
