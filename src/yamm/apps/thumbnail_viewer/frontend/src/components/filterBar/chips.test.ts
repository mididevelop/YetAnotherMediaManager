import assert from "node:assert/strict";
import { test } from "node:test";
import { DEFAULT_FILTERS, type Filters } from "../../types/index.ts";
import { moreChips } from "./chips.ts";

const chips = (patch: Partial<Filters>) => moreChips({ ...DEFAULT_FILTERS, ...patch });

test("the default filter has no chips", () => {
  assert.deepEqual(moreChips(DEFAULT_FILTERS), []);
});

test("each changed filter gets a chip that clears it", () => {
  const all = chips({
    rejectedOnly: true,
    rejected: true,
    missing: "only",
    media: "video",
    extension: "mkv",
    sizeFrom: 50 * 1024 ** 2,
    damaged: true,
    variants: true,
    camera: "EOS R6",
    lens: "RF 24-105",
    prompt: "  castle ",
    hasPrompt: "no",
    hasSuggestion: "yes",
  });
  assert.deepEqual(
    all.map((c) => [c.key, c.label]),
    [
      ["rejected", "nur abgelehnte"],
      ["missing", "nur fehlende"],
      ["media", "▶ nur Videos"],
      ["extension", ".mkv"],
      ["size", "Größe ≥ 50 MB"],
      ["damaged", "⚠ nur beschädigte"],
      ["variants", "≠ nur Varianten"],
      ["camera", "📷 EOS R6"],
      ["lens", "◎ RF 24-105"],
      ["prompt", "Prompt enthält „castle“"],
      ["hasPrompt", "nur ohne Prompt"],
      ["hasSuggestion", "nur mit ⇄ alternativem Prompt"],
    ],
  );
  // clearing every chip returns to the default
  const cleared = all.reduce<Filters>((f, c) => ({ ...f, ...c.clear }), { ...DEFAULT_FILTERS });
  assert.deepEqual(moreChips(cleared), []);
});

test("the date range is shown in German, an open end as …", () => {
  assert.deepEqual(
    chips({ takenFrom: "2026-01-05", takenTo: "2026-02-28" }).map((c) => [c.label, c.clear]),
    [["📅 05.01.2026 – 28.02.2026", { takenFrom: "", takenTo: "" }]],
  );
  assert.equal(chips({ takenTo: "2026-02-28" })[0].label, "📅 … – 28.02.2026");
});

test("a shot range gets one chip that clears both bounds", () => {
  const [iso] = chips({ isoFrom: 800 });
  assert.equal(iso.key, "iso");
  assert.match(iso.label, /^ISO .*800/);
  assert.deepEqual(iso.clear, { isoFrom: null, isoTo: null });
});

test("an empty prompt text and shown rejects without 'only' are named as such", () => {
  assert.deepEqual(chips({ prompt: "   " }), []);
  assert.equal(chips({ rejected: true })[0].label, "abgelehnte zeigen");
});
