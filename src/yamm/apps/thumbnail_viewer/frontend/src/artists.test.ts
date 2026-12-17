import assert from "node:assert/strict";
import { test } from "node:test";
import { artistTagsOf, charactersByWork, groupByLetter, isArtistPath, letterOf, workPathOf, matchesArtist, pinnedArtists, selectArtists, suggestArtists, type ArtistQuery } from "./artists.ts";
import type { Artist } from "./types/index.ts";

const artist = (label: string, more: Partial<Artist> = {}): Artist => ({
  tag_id: label.length,
  tag_path: `artist|${label}`,
  label,
  spellings: [],
  named: false,
  images: 10,
  videos: 0,
  rated: 10,
  rejected: 0,
  avg_rating: 3,
  last_imported: "2026-01-01T00:00:00",
  cover_id: 1,
  cover_chosen: false,
  pinned_at: null,
  folder: null,
  kind: "artist",
  characters: 0,
  work: null,
  ...more,
});

const query = (patch: Partial<ArtistQuery> = {}): ArtistQuery => ({
  text: "",
  sort: "name",
  descending: false,
  only: "",
  ...patch,
});

const labels = (artists: Artist[]) => artists.map((a) => a.label);

test("the letter goes by the first letter without accents and a leading 'the'", () => {
  assert.equal(letterOf("Émile"), "E");
  assert.equal(letterOf("the Rabbit"), "R");
  assert.equal(letterOf("Theodor"), "T");
  assert.equal(letterOf("3D Works"), "#");
  assert.equal(letterOf("_hidden"), "#");
  assert.equal(letterOf("zorn"), "Z");
});

test("the search ignores case, accents, spaces and signs and knows the spellings", () => {
  const kuma = artist("Studio Kuma", { spellings: ["kumasfm"] });
  assert.ok(matchesArtist(kuma, "studiokuma"));
  assert.ok(matchesArtist(kuma, "STUDIO_KU"));
  assert.ok(matchesArtist(kuma, "sfm"));
  assert.ok(matchesArtist(artist("Émile"), "emi"));
  assert.ok(!matchesArtist(kuma, "bear"));
  assert.ok(matchesArtist(kuma, "  "));
});

test("by name without 'the', numbers naturally", () => {
  const list = [artist("b"), artist("the A"), artist("a10"), artist("a9"), artist("C")];
  assert.deepEqual(labels(selectArtists(list, query())), ["the A", "a9", "a10", "b", "C"]);
  assert.deepEqual(labels(selectArtists(list, query({ descending: true }))), ["C", "b", "a10", "a9", "the A"]);
});

test("artists without a rating come last either way, ties go by name", () => {
  const list = [artist("x", { avg_rating: null }), artist("b", { avg_rating: 4 }), artist("a", { avg_rating: 4 }), artist("c", { avg_rating: 2 })];
  assert.deepEqual(labels(selectArtists(list, query({ sort: "rating", descending: true }))), ["a", "b", "c", "x"]);
  assert.deepEqual(labels(selectArtists(list, query({ sort: "rating" }))), ["c", "a", "b", "x"]);
  const imported = [artist("old", { last_imported: "2025-01-01T00:00:00" }), artist("never", { last_imported: null }), artist("new", { last_imported: "2026-06-01T00:00:00" })];
  assert.deepEqual(labels(selectArtists(imported, query({ sort: "imported", descending: true }))), ["new", "old", "never"]);
});

test("only artists with unrated images or without a chosen cover", () => {
  const list = [artist("done"), artist("open", { rated: 3 }), artist("chosen", { cover_chosen: true })];
  assert.deepEqual(labels(selectArtists(list, query({ only: "unrated" }))), ["open"]);
  assert.deepEqual(labels(selectArtists(list, query({ only: "uncovered" }))), ["done", "open"]);
});

test("runs of one letter and the pinned ones by name", () => {
  const list = selectArtists([artist("Bob"), artist("anna"), artist("Ada"), artist("7th"), artist("Ben", { pinned_at: "2026-01-01" })], query());
  assert.deepEqual(
    groupByLetter(list).map(([letter, group]) => [letter, labels(group)]),
    [["#", ["7th"]], ["A", ["Ada", "anna"]], ["B", ["Ben", "Bob"]]],
  );
  assert.deepEqual(labels(pinnedArtists(list)), ["Ben"]);
});

test("the artist tags of an image, sub-tags counting for their artist", () => {
  assert.deepEqual(artistTagsOf(["artist|Kuma|sketches", "artist|Kuma", "Artist|Bo", "car", "series|artist"]), ["artist|Kuma", "Artist|Bo"]);
});

test("the artist field proposes names first, then contained text, then spellings", () => {
  const all = [
    artist("Bobby Tables", { images: 5 }),
    artist("the Bob", { images: 1 }),
    artist("Bob Ross", { images: 9 }),
    artist("Kebob", { images: 50 }),
    artist("Studio Kuma", { spellings: ["bob_kuma"], images: 99 }),
    artist("Ann"),
  ];
  const got = suggestArtists(all, "bo b");
  assert.deepEqual(
    got.map((s) => s.artist.label),
    ["Bob Ross", "Bobby Tables", "the Bob", "Kebob", "Studio Kuma"],
  );
  assert.equal(got.at(-1)?.spelling, "bob_kuma");
  assert.equal(got[0].spelling, null);
  // chosen ones are left out, at most `limit`, nothing without text
  assert.deepEqual(
    suggestArtists(all, "bob", ["ARTIST|Bob Ross"], 2).map((s) => s.artist.label),
    ["Bobby Tables", "the Bob"],
  );
  assert.deepEqual(suggestArtists(all, " - "), []);
});

test("only tags right below 'artist' are artists", () => {
  assert.ok(isArtistPath("artist|Ann") && isArtistPath("Artist|the Bob"));
  assert.ok(!isArtistPath("artist") && !isArtistPath("artist| ") && !isArtistPath("artist|Ann|sketches"));
  assert.ok(!isArtistPath("artists|Ann"));
});

test("works are found by their characters; characters carry their work", () => {
  const tifa = artist("Tifa Lockhart", { kind: "character", tag_path: "Final Fantasy|Tifa Lockhart", work: "Final Fantasy" });
  const kasumi = artist("Kasumi", { kind: "character", tag_path: "Dead or Alive|Kasumi", work: "Dead or Alive" });
  const hits = charactersByWork([tifa, kasumi], "tifa");
  assert.deepEqual([...hits], [["final fantasy", ["Tifa Lockhart"]]]);
  const works = [
    artist("Final Fantasy", { kind: "series", tag_path: "Final Fantasy", characters: 2 }),
    artist("Dead or Alive", { kind: "series", tag_path: "Dead or Alive", characters: 1 }),
  ];
  const shown = selectArtists(works, query({ text: "tifa" }), (w) => hits.has(w.tag_path.toLowerCase()));
  assert.deepEqual(
    shown.map((w) => w.label),
    ["Final Fantasy"],
  );
  assert.deepEqual(
    selectArtists(works, query({ sort: "characters", descending: true })).map((w) => w.label),
    ["Final Fantasy", "Dead or Alive"],
  );
  // the field proposes characters with their work, two of a name stay apart
  const other = artist("Kasumi", { kind: "character", tag_path: "Ninja Gaiden|Kasumi", work: "Ninja Gaiden" });
  assert.deepEqual(
    suggestArtists([kasumi, other], "kas").map((s) => s.artist.work),
    ["Dead or Alive", "Ninja Gaiden"],
  );
  assert.equal(workPathOf("Final Fantasy|Tifa"), "Final Fantasy");
});
