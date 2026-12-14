import assert from "node:assert/strict";
import { test } from "node:test";
import { topicFilter, usableAsBasis } from "./topics.ts";
import { DEFAULT_FILTERS } from "./types/index.ts";

test("the basis decides which images are grouped, never stacked or rejected ones", () => {
  const all = topicFilter("all", { ...DEFAULT_FILTERS, tags: ["a"] });
  assert.deepEqual([all.tags, all.ratingOp, all.minRating, all.rejected, all.stackSeries], [[], "ge", 0, false, false]);
  assert.equal(topicFilter("untagged", DEFAULT_FILTERS).untagged, true);
  const rated = topicFilter("rated:3", DEFAULT_FILTERS);
  assert.deepEqual([rated.ratingOp, rated.minRating], ["ge", 3]);
});

test("the catalog filter is taken as it is", () => {
  const filters = { ...DEFAULT_FILTERS, tags: ["a"], rejected: true };
  assert.deepEqual(topicFilter("filter", filters), { ...filters, stackSeries: false });
});

test("a ranking by likeness is no basis", () => {
  assert.equal(usableAsBasis(DEFAULT_FILTERS), true);
  assert.equal(usableAsBasis({ ...DEFAULT_FILTERS, content: "red" }), false);
  assert.equal(usableAsBasis({ ...DEFAULT_FILTERS, contentLike: { id: 1, name: "a" } }), false);
});
