import assert from "node:assert/strict";
import { test } from "node:test";
import { DEFAULT_FILTERS } from "../../types/index.ts";
import { searchChips } from "./searchScope.ts";

const filters = { ...DEFAULT_FILTERS, filename: "city", content: " dog ", prompt: "castle" };

test("the texts of the other scopes are chips, the one in the field is not", () => {
  assert.deepEqual(
    searchChips(filters, "text").map((c) => c.label),
    ["Inhalt „dog“", "Prompt enthält „castle“"],
  );
  assert.deepEqual(
    searchChips(filters, "name").map((c) => c.label),
    ["Text „city“", "Inhalt „dog“", "Prompt enthält „castle“"],
  );
  assert.deepEqual(searchChips(DEFAULT_FILTERS, "name"), []);
});

test("a chip clears its own text only", () => {
  const [text] = searchChips(filters, "prompt");
  assert.deepEqual(text.clear, { filename: "" });
});
