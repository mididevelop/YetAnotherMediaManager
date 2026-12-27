import assert from "node:assert/strict";
import { test } from "node:test";
import { DEFAULT_FILTERS, type Filters } from "../types/index.ts";
import { dateRange, exactTexts, exportBody, filterBody } from "./body.ts";

const body = (patch: Partial<Filters>) => filterBody({ ...DEFAULT_FILTERS, ...patch });

test("a date range ends at the start of the day after its last day", () => {
  assert.deepEqual(dateRange({ ...DEFAULT_FILTERS, takenFrom: "2026-03-01", takenTo: "2026-03-31" }), {
    taken_from: "2026-03-01T00:00:00",
    taken_to: "2026-04-01T00:00:00",
  });
  assert.equal(dateRange({ ...DEFAULT_FILTERS, takenTo: "2026-12-31" }).taken_to, "2027-01-01T00:00:00");
  assert.equal(dateRange({ ...DEFAULT_FILTERS, takenTo: "2028-02-28" }).taken_to, "2028-02-29T00:00:00");
  assert.deepEqual(dateRange(DEFAULT_FILTERS), { taken_from: null, taken_to: null });
});

test("empty texts and 'all' are sent as null", () => {
  const sent = body({ filename: "  ", prompt: " ", media: "all", extension: "" });
  assert.equal(sent.filename, null);
  assert.equal(sent.prompt, null);
  assert.equal(sent.media, null);
  assert.equal(sent.extension, null);
  assert.equal(body({ filename: " cat.jpg " }).filename, "cat.jpg");
  assert.equal(body({ media: "video" }).media, "video");
});

test("prompt presence becomes a yes/no/any flag", () => {
  assert.equal(body({ hasPrompt: "any" }).has_prompt, null);
  assert.equal(body({ hasPrompt: "yes" }).has_prompt, true);
  assert.equal(body({ hasPrompt: "no" }).has_prompt, false);
  assert.equal(body({ hasSuggestion: "yes" }).has_suggestion, true);
});

test("names follow the API, a series and topic are sent by id", () => {
  const sent = body({
    excludeTags: ["a"],
    rejectedOnly: true,
    isoFrom: 100,
    sizeFrom: 1024,
    stackSeries: false,
    series: { id: 7, name: "S" },
  } as Partial<Filters>);
  assert.deepEqual(sent.exclude_tags, ["a"]);
  assert.equal(sent.rejected_only, true);
  assert.equal(sent.iso_from, 100);
  assert.deepEqual([sent.size_from, sent.size_to], [1024, null]);
  assert.equal(sent.stack, false);
  assert.equal(sent.series_id, 7);
  assert.equal(sent.cluster_id, null);
  assert.equal(sent.recursive, false);
});

test("an export names the images or the filter", () => {
  assert.deepEqual(exportBody({ image_ids: [1, 2] }), { image_ids: [1, 2] });
  assert.deepEqual(exportBody({ filter: DEFAULT_FILTERS }), { filter: filterBody(DEFAULT_FILTERS) });
});

test("an exact paste sends every text field, missing ones cleared", () => {
  assert.deepEqual(exactTexts({ title: "T", notes: "N" }), {
    title: "T",
    description: "",
    creator: "",
    publisher: "",
    rights: "",
    notes: "N",
  });
});
