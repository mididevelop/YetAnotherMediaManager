import assert from "node:assert/strict";
import { test } from "node:test";
import { describeEdit } from "./describeEdit.ts";

test("the notice names rating, reject and color labels", () => {
  assert.equal(describeEdit({ rating: 3 }), "Bewertung ★★★");
  assert.equal(describeEdit({ rating: 0 }), "Bewertung entfernt");
  assert.equal(describeEdit({ rejected: true }), "Abgelehnt");
  assert.equal(describeEdit({ rejected: false }), "Ablehnung aufgehoben");
  assert.equal(describeEdit({ add_labels: [1] }), "Farbmarken geändert");
  assert.equal(describeEdit({ remove_labels: [0] }), "Farbmarken geändert");
  assert.equal(describeEdit({ rating: 5, rejected: false }), "Bewertung ★★★★★, Ablehnung aufgehoben");
});

test("other changes are metadata", () => {
  assert.equal(describeEdit({ title: "x" }), "Metadaten geändert");
  assert.equal(describeEdit({ add_labels: [] }), "Metadaten geändert");
});
