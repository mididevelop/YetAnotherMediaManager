import assert from "node:assert/strict";
import { test } from "node:test";
import { generatorLine, generatorParameters, otherNotes, tokenLevel } from "./promptSuggestion.ts";

test("tokens fit one chunk, break into two, or run too long", () => {
  assert.equal(tokenLevel(68), "fits");
  assert.equal(tokenLevel(75), "fits");
  assert.equal(tokenLevel(76), "breaks");
  assert.equal(tokenLevel(150), "breaks");
  assert.equal(tokenLevel(151), "long");
});

test("generator values for display and for pasting", () => {
  const g = { width: 1216, height: 832, cfg: 3.5, steps: 30, sampler: "DPM++ 2M Karras" };
  assert.equal(generatorLine(g), "1216 × 832 · CFG 3,5 · 30 Steps · DPM++ 2M Karras");
  assert.equal(generatorParameters(g), "Steps: 30, Sampler: DPM++ 2M Karras, CFG scale: 3.5, Size: 1216x832");
  const unsized = { cfg: 6, steps: 30, sampler: "Euler" };
  assert.equal(generatorLine(unsized), "CFG 6 · 30 Steps · Euler");
  assert.equal(generatorParameters(unsized), "Steps: 30, Sampler: Euler, CFG scale: 6");
});

test("notes leave out what the marks show", () => {
  const notes =
    "Ohne Modell übernommen (schon Stichworte). LoRAs übernommen – passen sie zum Zielmodell? " +
    "Fehlt: lantern, fog. Für SDXL: CFG 3,5 → 6";
  assert.equal(
    otherNotes(notes, { path: "mechanical", missing: ["lantern", "fog"] }),
    "LoRAs übernommen – passen sie zum Zielmodell? Für SDXL: CFG 3,5 → 6",
  );
  // without details (proposals made before) the notes stay whole
  assert.equal(otherNotes(notes, null), notes);
  assert.equal(otherNotes("Fehlt: fog", { path: "model", missing: ["fog"] }), null);
  assert.equal(otherNotes(null, { path: "model" }), null);
  // flaws and a second answer are shown as marks
  const flawed = "Mängel (auch neu gezogen): keine Kommas. Für SDXL: CFG 4 → 6";
  assert.equal(
    otherNotes(flawed, { path: "model", flaws: ["keine Kommas"], retried: true }),
    "Für SDXL: CFG 4 → 6",
  );
  assert.equal(
    otherNotes("Neu gezogen: die erste Antwort hatte Mängel", { path: "model", retried: true }),
    null,
  );
});
