import assert from "node:assert/strict";
import { test } from "node:test";
import { BLOCK_MAX, GROUP_FROM, groupEntries, groupId, groupOf } from "./treeGroups.ts";

const same = (s: string) => s;
const names = (prefix: string, n: number, pad = 3) =>
  Array.from({ length: n }, (_, i) => `${prefix}${String(i).padStart(pad, "0")}`);

test("a short level stays flat", () => {
  assert.equal(groupEntries(names("a", GROUP_FROM - 1), same), null);
});

test("letters with # first; 'the', accents and other scripts", () => {
  const words = [
    ...names("alpha", 15),
    ...names("bravo", 15),
    "the Bob",
    "Émile",
    "007 agent",
    "Юрий",
    ...names("zulu", 10),
  ];
  const groups = groupEntries(words, same);
  assert.ok(groups);
  assert.deepEqual(
    groups.map((g) => g.key),
    ["#", "A", "B", "E", "Z"],
  );
  assert.deepEqual(groups[0].entries.sort(), ["007 agent", "Юрий"].sort());
  assert.ok(groups[2].entries.includes("the Bob"));
  assert.deepEqual(groups[3].entries, ["Émile"]);
});

test("entries in a group are sorted by name without 'the', numbers by value", () => {
  const words = [...names("a", 20), ...names("x", 20), "the Bob", "Bert", "bz", "b10", "b9"];
  const groups = groupEntries(words, same);
  const b = groups?.find((g) => g.key === "B");
  assert.deepEqual(b?.entries, ["b9", "b10", "Bert", "the Bob", "bz"]);
});

test("a too big letter is split into blocks with telling prefixes", () => {
  const titles = [
    ...Array.from({ length: 150 }, (_, i) => `commission_-_${String.fromCharCode(97 + (i % 26))}${i}_temon`),
    ...names("anri_", 20),
    ...names("lucky_series_", 24),
  ];
  const groups = groupEntries(titles, same);
  assert.ok(groups);
  const blocks = groups.filter((g) => g.key.startsWith("C"));
  assert.equal(blocks.length, 3);
  for (const block of blocks) {
    assert.ok(block.entries.length <= BLOCK_MAX);
    assert.match(block.label, /^Commission_-_\w+ – Commission_-_\w+$/);
  }
  assert.equal(new Set(groups.map((g) => g.key)).size, groups.length);
  assert.deepEqual(
    groups.map((g) => g.entries.length).reduce((a, b) => a + b),
    titles.length,
  );
});

test("one letter only: the level shows the blocks", () => {
  const groups = groupEntries(names("S01_", 100), same);
  assert.deepEqual(
    groups?.map((g) => g.label),
    ["S01_00 – S01_04", "S01_05 – S01_09"],
  );
  assert.deepEqual(
    groups?.map((g) => g.entries.length),
    [50, 50],
  );
});

test("blocks are about equal in size", () => {
  const groups = groupEntries(names("k", 130), same);
  assert.ok(groups);
  assert.deepEqual(
    groups.map((g) => g.entries.length),
    [43, 44, 43],
  );
});

test("fewer than three groups stay flat", () => {
  assert.equal(groupEntries([...names("a", 30), ...names("b", 30)], same), null);
});

test("groupOf and groupId", () => {
  const groups = groupEntries([...names("a", 20), ...names("b", 20), ...names("c", 5)], same);
  assert.ok(groups);
  assert.equal(groupOf(groups, (e) => e === "b007")?.key, "B");
  assert.equal(groupId("/mnt/d/artists", "B"), "/mnt/d/artists#B");
});
