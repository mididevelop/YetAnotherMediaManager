import assert from "node:assert/strict";
import { test } from "node:test";
import { doubt, parseSpellings, selectNames } from "./names.ts";
import type { CatalogName } from "./types/index.ts";

const name = (patch: Partial<CatalogName>): CatalogName => ({
  id: 1,
  kind: "series",
  label: "final fantasy",
  spellings: [],
  series_id: null,
  state: "proposed",
  anywhere: true,
  tag: "final fantasy",
  tag_exists: false,
  similar: false,
  takes_over: null,
  images: 10,
  elsewhere: 3,
  unsure: 0,
  ...patch,
});

test("names worth a look are told apart from clear ones", () => {
  assert.equal(doubt(name({})), null);
  assert.equal(doubt(name({ label: "half-life" })), null);
  assert.match(doubt(name({ label: "control" })) ?? "", /einzelnes Wort/);
  assert.equal(doubt(name({ label: "control", elsewhere: 0 })), null);
  assert.equal(doubt(name({ label: "control", anywhere: false })), null);
  assert.match(doubt(name({ similar: true })) ?? "", /ähnlich/);
  assert.match(doubt(name({ kind: "artist", takes_over: "ganseki" })) ?? "", /ganseki/);
  assert.match(doubt(name({ kind: "other", label: "car" })) ?? "", /überall/);
  assert.equal(doubt(name({ kind: "other", state: "approved" })), null);
});

test("names are filtered by state, kind and text and sorted by tag", () => {
  const names = [
    name({ id: 1, tag: "witcher", label: "witcher" }),
    name({ id: 2, kind: "artist", tag: "artist|rrostek", label: "rrostek", spellings: ["rrosteksfm"] }),
    name({ id: 3, state: "ignored", tag: "control" }),
  ];
  const all = { state: "proposed", kind: "", text: "", check: false } as const;
  const ids = (q: Parameters<typeof selectNames>[1]) => selectNames(names, q).map((n) => n.id);
  assert.deepEqual(ids(all), [2, 1]);
  assert.deepEqual(ids({ ...all, kind: "artist" }), [2]);
  assert.deepEqual(ids({ ...all, text: "SFM" }), [2]);
  assert.deepEqual(ids({ ...all, state: "ignored" }), [3]);
  assert.deepEqual(ids({ ...all, check: true }), [1]);
});

test("spellings are separated by commas", () => {
  assert.deepEqual(parseSpellings(" rrosteksfm, r. rostek ,,rrosteksfm"), ["rrosteksfm", "r. rostek"]);
});
