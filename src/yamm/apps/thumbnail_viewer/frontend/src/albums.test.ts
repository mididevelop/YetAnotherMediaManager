import assert from "node:assert/strict";
import { test } from "node:test";
import { albumFilters, describeAdded, withValidOrder } from "./albums.ts";
import { filterBody } from "./api/body.ts";
import { DEFAULT_FILTERS } from "./types/index.ts";

test("an album shows all its images in its order", () => {
  const filters = albumFilters({ id: 7, name: "Urlaub" });
  assert.equal(filters.order, "album");
  const body = filterBody(filters);
  assert.equal(body.collection_id, 7);
  assert.deepEqual([body.min_rating, body.rating_op, body.rejected, body.missing, body.stack], [0, "ge", true, "show", false]);
  assert.equal(filterBody(DEFAULT_FILTERS).collection_id, null);
});

test("the order of an album ends with the album", () => {
  const open = albumFilters({ id: 7, name: "Urlaub" });
  assert.equal(withValidOrder(open), open);
  assert.equal(withValidOrder({ ...open, album: null }).order, "taken_desc");
  assert.equal(withValidOrder({ ...open, album: null, order: "name" }).order, "name");
});

test("adding to an album says what was new", () => {
  assert.equal(describeAdded("A", 12, 3), "12 Bilder zum Album „A“ hinzugefügt, 3 waren schon drin.");
  assert.equal(describeAdded("A", 1, 1), "1 Bild zum Album „A“ hinzugefügt, 1 war schon drin.");
  assert.equal(describeAdded("A", 0, 2), "Schon alle im Album „A“.");
});
