import assert from "node:assert/strict";
import { test } from "node:test";
import { editForKey, gridKeyAction, type GridState, type KeyPress } from "./keys.ts";
import type { CatalogImage } from "./types";

function press(key: string, mods: Partial<KeyPress> = {}): KeyPress {
  return { key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...mods };
}

function image(id: number, part: Partial<CatalogImage> = {}): CatalogImage {
  return { id, rejected: false, color_labels: [], ...part } as CatalogImage;
}

/** 8 images in rows of 3; cursor on the fifth (index 4), nothing selected */
function grid(part: Partial<GridState> = {}): GridState {
  const images = Array.from({ length: 8 }, (_, i) => image(i + 10));
  return { images, cursor: 4, selected: new Set(), columns: 3, canPaste: false, ...part };
}

test("digits set the rating, R and F1–F5 toggle reject and color labels", () => {
  const plain = [image(1), image(2)];
  assert.deepEqual(editForKey(press("0"), plain), { rating: 0 });
  assert.deepEqual(editForKey(press("5"), plain), { rating: 5 });
  assert.equal(editForKey(press("6"), plain), null);
  assert.deepEqual(editForKey(press("r"), plain), { rejected: true });
  assert.deepEqual(editForKey(press("R"), plain), { rejected: true });
  assert.deepEqual(editForKey(press("F1"), plain), { add_labels: [0] });
  assert.deepEqual(editForKey(press("F5"), plain), { add_labels: [4] });
  assert.equal(editForKey(press("F6"), plain), null);
  assert.equal(editForKey(press("x"), plain), null);
});

test("a toggle switches off only when every image has it", () => {
  const mixed = [image(1, { rejected: true, color_labels: [2] }), image(2)];
  assert.deepEqual(editForKey(press("r"), mixed), { rejected: true });
  assert.deepEqual(editForKey(press("F3"), mixed), { add_labels: [2] });
  const all = [image(1, { rejected: true, color_labels: [2] }), image(2, { rejected: true, color_labels: [0, 2] })];
  assert.deepEqual(editForKey(press("r"), all), { rejected: false });
  assert.deepEqual(editForKey(press("F3"), all), { remove_labels: [2] });
});

test("no edit without images or with Ctrl, Alt or Meta", () => {
  assert.equal(editForKey(press("3"), []), null);
  for (const mod of ["ctrlKey", "metaKey", "altKey"] as const) {
    assert.equal(editForKey(press("3", { [mod]: true }), [image(1)]), null);
  }
  assert.deepEqual(editForKey(press("3", { shiftKey: false }), [image(1)]), { rating: 3 });
});

test("arrows move the cursor by one and by a row, within the grid", () => {
  assert.deepEqual(gridKeyAction(press("ArrowRight"), grid()), { kind: "move", to: 5, extend: false });
  assert.deepEqual(gridKeyAction(press("ArrowLeft"), grid()), { kind: "move", to: 3, extend: false });
  assert.deepEqual(gridKeyAction(press("ArrowUp"), grid()), { kind: "move", to: 1, extend: false });
  assert.deepEqual(gridKeyAction(press("ArrowDown"), grid()), { kind: "move", to: 7, extend: false });
  // clamped at both ends
  assert.deepEqual(gridKeyAction(press("ArrowDown"), grid({ cursor: 6 })), { kind: "move", to: 7, extend: false });
  assert.deepEqual(gridKeyAction(press("ArrowUp"), grid({ cursor: 1 })), { kind: "move", to: 0, extend: false });
  assert.deepEqual(gridKeyAction(press("ArrowLeft"), grid({ cursor: 0 })), { kind: "move", to: 0, extend: false });
});

test("without a cursor an arrow starts at the first image; Shift extends the selection", () => {
  assert.deepEqual(gridKeyAction(press("ArrowDown"), grid({ cursor: null })), { kind: "move", to: 0, extend: false });
  assert.deepEqual(gridKeyAction(press("ArrowRight", { shiftKey: true }), grid()), {
    kind: "move",
    to: 5,
    extend: true,
  });
  assert.equal(gridKeyAction(press("ArrowRight", { ctrlKey: true }), grid()), null);
  assert.equal(gridKeyAction(press("ArrowRight", { altKey: true }), grid()), null);
});

test("Space toggles and Enter opens the image under the cursor", () => {
  assert.deepEqual(gridKeyAction(press(" "), grid()), { kind: "toggle", id: 14 });
  assert.deepEqual(gridKeyAction(press("Enter"), grid()), { kind: "open", index: 4 });
  assert.equal(gridKeyAction(press(" "), grid({ cursor: null })), null);
  assert.equal(gridKeyAction(press("Enter"), grid({ cursor: null })), null);
});

test("Ctrl+A selects every loaded image, Esc clears the selection", () => {
  assert.deepEqual(gridKeyAction(press("a", { ctrlKey: true }), grid()), {
    kind: "selectAll",
    ids: [10, 11, 12, 13, 14, 15, 16, 17],
  });
  assert.deepEqual(gridKeyAction(press("A", { metaKey: true }), grid())?.kind, "selectAll");
  assert.deepEqual(gridKeyAction(press("Escape"), grid()), { kind: "clear" });
});

test("metadata keys act on the selection, else on the image under the cursor", () => {
  assert.deepEqual(gridKeyAction(press("4"), grid()), { kind: "edit", ids: [14], edit: { rating: 4 } });
  assert.deepEqual(gridKeyAction(press("4"), grid({ selected: new Set([16, 11]) })), {
    kind: "edit",
    ids: [11, 16], // in grid order
    edit: { rating: 4 },
  });
  assert.equal(gridKeyAction(press("4"), grid({ cursor: null })), null);
});

test("Ctrl+C copies from exactly one image, Ctrl+V pastes only with something copied", () => {
  const images = grid().images;
  assert.deepEqual(gridKeyAction(press("c", { ctrlKey: true }), grid()), { kind: "copy", image: images[4] });
  assert.equal(gridKeyAction(press("c", { ctrlKey: true }), grid({ selected: new Set([10, 11]) })), null);
  assert.equal(gridKeyAction(press("v", { ctrlKey: true }), grid()), null);
  assert.deepEqual(gridKeyAction(press("v", { ctrlKey: true }), grid({ canPaste: true, selected: new Set([10, 11]) })), {
    kind: "paste",
    ids: [10, 11],
  });
  assert.equal(gridKeyAction(press("v", { ctrlKey: true }), grid({ canPaste: true, cursor: null })), null);
});

test("an empty grid and unknown keys do nothing", () => {
  assert.equal(gridKeyAction(press("ArrowRight"), grid({ images: [], cursor: null })), null);
  assert.equal(gridKeyAction(press("Escape"), grid({ images: [], cursor: null })), null);
  assert.equal(gridKeyAction(press("x"), grid()), null);
  assert.equal(gridKeyAction(press("Tab"), grid()), null);
});
