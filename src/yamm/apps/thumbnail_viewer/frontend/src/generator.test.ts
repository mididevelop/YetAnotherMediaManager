import assert from "node:assert/strict";
import { test } from "node:test";
import { generatorParts, parseNumber, rangeText, settingFilter } from "./generator.ts";

const none = { promptModel: null, promptSampler: null, stepsFrom: null, stepsTo: null, cfgFrom: null, cfgTo: null };

test("ranges as text", () => {
  assert.equal(rangeText(null, null), null);
  assert.equal(rangeText(20, 30), "20 – 30");
  assert.equal(rangeText(7, 7), "7");
  assert.equal(rangeText(3.5, null), "≥ 3.5");
  assert.equal(rangeText(null, 30), "≤ 30");
});

test("the generator settings that are set become parts", () => {
  assert.deepEqual(generatorParts(none), []);
  const parts = generatorParts({ ...none, promptModel: "sdxl", stepsFrom: 20, cfgTo: 7 });
  assert.deepEqual(
    parts.map((p) => [p.key, p.label]),
    [
      ["promptModel", "🎛 sdxl"],
      ["steps", "Steps ≥ 20"],
      ["cfg", "CFG ≤ 7"],
    ],
  );
  assert.deepEqual(parts[1].clear, { stepsFrom: null, stepsTo: null });
});

test("typed numbers and statistics rows as filters", () => {
  assert.equal(parseNumber("3,5"), 3.5);
  assert.equal(parseNumber(""), null);
  assert.equal(parseNumber("x"), null);
  assert.deepEqual(settingFilter("cfg", 7), { cfgFrom: 7, cfgTo: 7 });
  assert.deepEqual(settingFilter("model", "flux"), { promptModel: "flux" });
});
