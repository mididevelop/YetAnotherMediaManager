import assert from "node:assert/strict";
import { test } from "node:test";
import { parseSlideshowHash, slideshowHash } from "./address.ts";

test("the address names a collection, optionally mixing and a display time", () => {
  assert.deepEqual(parseSlideshowHash("#slideshow?collection=7"), { collection: 7 });
  assert.deepEqual(parseSlideshowHash("#slideshow?collection=7&shuffle=1&seconds=8"), {
    collection: 7,
    shuffle: true,
    seconds: 8,
  });
  assert.deepEqual(parseSlideshowHash("#slideshow?collection=7&shuffle=0"), { collection: 7, shuffle: false });
});

test("other addresses and invalid collections start nothing", () => {
  for (const hash of ["", "#jobs", "#slideshow", "#slideshow?collection=x", "#slideshow?collection=-1", "#slideshows?collection=1"]) {
    assert.equal(parseSlideshowHash(hash), null, hash);
  }
});

test("the display time stays within its limits", () => {
  assert.equal(parseSlideshowHash("#slideshow?collection=1&seconds=1000")?.seconds, 60);
  assert.equal(parseSlideshowHash("#slideshow?collection=1&seconds=1")?.seconds, 2);
  assert.equal(parseSlideshowHash("#slideshow?collection=1&seconds=abc")?.seconds, undefined);
});

test("an address read back gives the same show", () => {
  const address = { collection: 3, shuffle: true, seconds: 10 };
  assert.deepEqual(parseSlideshowHash(slideshowHash(address)), address);
});
