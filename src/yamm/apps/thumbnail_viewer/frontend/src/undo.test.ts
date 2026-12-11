import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import type { UndoResult } from "./types";
import {
  announceUndoable,
  describeUndo,
  forgetUndo,
  lastOwnUndo,
  newUndoGroup,
  UNDOABLE_EVENT,
  undoable,
  undoNewestOwn,
  withUndoGroup,
} from "./undo.ts";

// the module announces actions on `window`; node has none
const page = new EventTarget();
(globalThis as { window?: unknown }).window = page;

beforeEach(() => {
  for (let group = lastOwnUndo(); group; group = lastOwnUndo()) forgetUndo(group);
});

function result(part: Partial<UndoResult>): UndoResult {
  return { id: 1, action: "edit", restored: 1, skipped: 0, image_ids: [], ...part };
}

class Gone extends Error {}

test("each action gets a key of its own that fits a query parameter", () => {
  const keys = new Set(Array.from({ length: 500 }, newUndoGroup));
  assert.equal(keys.size, 500);
  for (const key of keys) assert.match(key, /^[0-9a-z]+$/);
});

test("the key is added to the query of the request", () => {
  assert.equal(withUndoGroup("/api/catalog/edit", "k1"), "/api/catalog/edit?undo_group=k1");
  assert.equal(withUndoGroup("/api/catalog/edit?x=1", "k1"), "/api/catalog/edit?x=1&undo_group=k1");
  assert.equal(withUndoGroup("/a", "a&b"), "/a?undo_group=a%26b");
});

test("an announced action is the newest of this window and the page hears of it", () => {
  const heard: string[] = [];
  const listen = (event: Event) => heard.push((event as CustomEvent<string>).detail);
  page.addEventListener(UNDOABLE_EVENT, listen);
  announceUndoable("a");
  announceUndoable("b");
  page.removeEventListener(UNDOABLE_EVENT, listen);
  assert.deepEqual(heard, ["a", "b"]);
  assert.equal(lastOwnUndo(), "b");
  forgetUndo("b");
  assert.equal(lastOwnUndo(), "a");
  forgetUndo("unknown"); // a key of another window changes nothing
  assert.equal(lastOwnUndo(), "a");
});

test("only the newest 200 actions are kept", () => {
  for (let i = 0; i < 205; i++) announceUndoable(`k${i}`);
  let count = 0;
  for (let group = lastOwnUndo(); group; group = lastOwnUndo()) {
    if (count === 0) assert.equal(group, "k204");
    forgetUndo(group);
    count++;
  }
  assert.equal(count, 200);
});

test("an action is announced only once it succeeded", async () => {
  let key = "";
  const value = await undoable(async (group) => {
    key = group;
    assert.equal(lastOwnUndo(), undefined); // not yet
    return 42;
  });
  assert.equal(value, 42);
  assert.equal(lastOwnUndo(), key);
  await assert.rejects(
    undoable(async () => {
      throw new Error("failed");
    }),
  );
  assert.equal(lastOwnUndo(), key); // the failed action left no key
});

test("Strg+Z takes back the newest action and then the one before", async () => {
  announceUndoable("a");
  announceUndoable("b");
  const asked: string[] = [];
  const undo = async (group: string) => (asked.push(group), group);
  assert.equal(await undoNewestOwn(undo, () => false), "b");
  assert.equal(await undoNewestOwn(undo, () => false), "a");
  assert.equal(await undoNewestOwn(undo, () => false), null);
  assert.deepEqual(asked, ["b", "a"]);
});

test("actions with nothing to take back are passed over", async () => {
  announceUndoable("a");
  announceUndoable("empty");
  announceUndoable("done-in-history");
  const asked: string[] = [];
  const undo = async (group: string) => {
    asked.push(group);
    if (group !== "a") throw new Gone(group);
    return group;
  };
  assert.equal(await undoNewestOwn(undo, (error) => error instanceof Gone), "a");
  assert.deepEqual(asked, ["done-in-history", "empty", "a"]);
  assert.equal(lastOwnUndo(), undefined);
});

test("another error ends Strg+Z but forgets the action that failed", async () => {
  announceUndoable("a");
  announceUndoable("b");
  const undo = async (): Promise<string> => {
    throw new Error("server down");
  };
  await assert.rejects(undoNewestOwn(undo, (error) => error instanceof Gone), /server down/);
  assert.equal(lastOwnUndo(), "a");
});

test("the notice says what was taken back and what was skipped", () => {
  assert.equal(describeUndo(result({ restored: 1 })), "Rückgängig: 1 Bild zurückgesetzt.");
  assert.equal(describeUndo(result({ restored: 3 })), "Rückgängig: 3 Bilder zurückgesetzt.");
  assert.equal(
    describeUndo(result({ restored: 2, skipped: 1 })),
    "Rückgängig: 2 Bilder zurückgesetzt, 1 inzwischen erneut geändert und übersprungen.",
  );
  assert.equal(
    describeUndo(result({ action: "remove", restored: 1, skipped: 2 })),
    "Rückgängig: 1 Bild zurück in den Katalog geholt, 2 inzwischen wieder im Katalog und übersprungen.",
  );
  assert.equal(describeUndo(result({ restored: 0, skipped: 1 })).startsWith("Rückgängig: 0 Bilder"), true);
});
