import assert from "node:assert/strict";
import { test } from "node:test";
import { coverageRuns, verdictTitle } from "./promptCoverage.ts";
import type { CoveragePiece } from "./types";

const piece = (start: number, end: number, verdict: CoveragePiece["verdict"] = "clear"): CoveragePiece => ({
  start,
  end,
  phrase: "",
  kind: "phrase",
  group: null,
  verdict,
  z: 2.345,
  peer_z: null,
});

test("pieces and the text between them become runs in order", () => {
  const text = "red fox, {snow|rain}, 85mm";
  const runs = coverageRuns(text, [piece(15, 19), piece(0, 7), piece(10, 14), piece(22, 26)]);
  assert.deepEqual(
    runs.map((r) => [r.text, r.piece !== null]),
    [
      ["red fox", true],
      [", {", false],
      ["snow", true],
      ["|", false],
      ["rain", true],
      ["}, ", false],
      ["85mm", true],
    ],
  );
});

test("overlapping or broken pieces are skipped, the text stays whole", () => {
  const text = "abcdefgh";
  const runs = coverageRuns(text, [piece(0, 4), piece(2, 6), piece(6, 20), piece(7, 7)]);
  assert.equal(runs.map((r) => r.text).join(""), text);
  assert.equal(runs.filter((r) => r.piece).length, 1);
});

test("the tooltip names the verdict and the scores", () => {
  assert.equal(verdictTitle(piece(0, 1)), "deutlich zu sehen · z 2.3 gegen den Katalog");
  assert.equal(verdictTitle({ ...piece(0, 1, "technical"), z: null }), "Technik- oder Qualitätsangabe, nicht prüfbar");
});
