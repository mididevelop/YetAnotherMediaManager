import assert from "node:assert/strict";
import { test } from "node:test";
import { hasVariants, variantStats } from "./promptVariants.ts";

test("variant groups are found in a prompt", () => {
  assert.equal(hasVariants("a {red|blue} fox"), true);
  assert.equal(hasVariants("a {red} fox | snow"), false);
  assert.equal(hasVariants("plain"), false);
});

test("images are counted per alternative with their ratings", () => {
  const image = (id: number, chosen: (number | null)[], rating = 0, rejected = false) => ({
    id,
    path: `/p/${id}.jpg`,
    rating,
    rejected,
    chosen,
  });
  const stats = variantStats({
    groups: [
      ["bicycle", "gate"],
      ["shirt", "camisole"],
    ],
    analysed: true,
    images: [image(1, [0, 0], 4), image(2, [1, 0], 2), image(3, [1, null], 0, true), image(4, [1, 0], 3)],
  });
  assert.deepEqual(
    stats[0].alternatives.map((a) => [a.text, a.images, a.rated, a.meanRating, a.rejected]),
    [
      ["bicycle", 1, 1, 4, 0],
      ["gate", 3, 2, 2.5, 1],
    ],
  );
  assert.deepEqual(stats[0].alternatives[1].paths, ["/p/2.jpg", "/p/3.jpg", "/p/4.jpg"]);
  assert.equal(stats[0].unclear, 0);
  assert.equal(stats[1].unclear, 1);
  assert.equal(stats[1].alternatives[1].images, 0);
  assert.equal(stats[1].alternatives[1].meanRating, null);
});
