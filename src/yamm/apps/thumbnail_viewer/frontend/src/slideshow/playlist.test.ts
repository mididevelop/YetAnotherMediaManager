import assert from "node:assert/strict";
import { test } from "node:test";
import { BLOCK, inGridOrder, Playlist, shuffled } from "./playlist.ts";

interface Item {
  id: number;
  rejected?: boolean;
}

const range = (n: number, from = 1) => Array.from({ length: n }, (_, i) => from + i);

/** A fake `images/by-id`: records the requested blocks, leaves out `gone` ids. */
function server(options: { gone?: number[]; rejected?: number[] } = {}) {
  const calls: number[][] = [];
  const fetch = async (ids: number[]) => {
    calls.push(ids);
    return Object.fromEntries(
      ids
        .filter((id) => !options.gone?.includes(id))
        .map((id) => [String(id), { id, rejected: options.rejected?.includes(id) ?? false }]),
    );
  };
  return { calls, fetch };
}

const accept = (item: Item) => !item.rejected;

async function walk(list: Playlist<Item>, steps: number): Promise<number[]> {
  const seen = [(await list.current())!.id];
  for (let i = 0; i < steps; i++) {
    list.next();
    seen.push((await list.current())!.id);
  }
  return seen;
}

test("mixing with a seed is stable and keeps every id", () => {
  const ids = range(50);
  assert.deepEqual(shuffled(ids, 7), shuffled(ids, 7));
  assert.notDeepEqual(shuffled(ids, 7), shuffled(ids, 8));
  assert.notDeepEqual(shuffled(ids, 7), ids);
  assert.deepEqual([...shuffled(ids, 7)].sort((a, b) => a - b), ids);
});

test("back gives the same image again, mixed too", async () => {
  const { fetch } = server();
  const list = new Playlist<Item>(range(30), { fetch, shuffle: true, seed: 3 });
  const forward = await walk(list, 5);
  const back = [forward[5]];
  for (let i = 0; i < 5; i++) {
    list.previous();
    back.push((await list.current())!.id);
  }
  assert.deepEqual(back.reverse(), forward);
});

test("a mixed show starts at the chosen image, a plain one at its place", async () => {
  const { fetch } = server();
  const mixed = new Playlist<Item>(range(30), { fetch, shuffle: true, seed: 1, startId: 17 });
  assert.equal((await mixed.current())!.id, 17);
  const plain = new Playlist<Item>(range(30), { fetch, startId: 17 });
  assert.equal(plain.index, 16);
});

test("images are fetched in blocks, the next one once 20 are left", async () => {
  const { calls, fetch } = server();
  const list = new Playlist<Item>(range(1000), { fetch, loop: false });
  await list.current();
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0], range(BLOCK));
  await walk(list, BLOCK - 21); // at image 80: images 81..100 ahead, all fetched
  assert.equal(calls.length, 1);
  list.next();
  await list.current(); // at image 81: image 101 is among the next 20
  assert.equal(calls.length, 2);
  assert.deepEqual(calls[1], range(BLOCK, BLOCK + 1));
  assert.equal(list.length, 1000);
});

test("jumping to the end fetches the block there", async () => {
  const { calls, fetch } = server();
  const list = new Playlist<Item>(range(1000), { fetch, loop: false });
  list.last();
  assert.equal((await list.current())!.id, 1000);
  assert.deepEqual(calls[0], [1000]); // nothing beyond the end without loop
});

test("removed and rejected images are skipped", async () => {
  const { fetch } = server({ gone: [2, 4], rejected: [3] });
  const list = new Playlist<Item>(range(6), { fetch, accept, loop: false });
  assert.deepEqual(await walk(list, 2), [1, 5, 6]);
  assert.equal(list.length, 3);
  assert.equal(list.next(), false); // the end without loop
});

test("a show of only unplayable images runs empty", async () => {
  const { fetch } = server({ gone: [1], rejected: [2, 3] });
  const list = new Playlist<Item>(range(3), { fetch, accept });
  assert.equal(await list.current(), undefined);
  assert.equal(list.length, 0);
  assert.equal(list.next(), false);
});

test("the show loops, mixed in a new order", async () => {
  const { fetch } = server();
  const plain = new Playlist<Item>(range(3), { fetch });
  assert.deepEqual(await walk(plain, 4), [1, 2, 3, 1, 2]);
  plain.first();
  assert.equal(plain.previous(), true);
  assert.equal(plain.currentId, 3);

  const mixed = new Playlist<Item>(range(20), { fetch, shuffle: true, seed: 5 });
  const round = [...mixed.ids];
  mixed.last();
  mixed.next();
  assert.equal(mixed.index, 0);
  assert.notDeepEqual([...mixed.ids], round);
  assert.deepEqual([...mixed.ids].sort((a, b) => a - b), range(20));
});

test("removing the shown image moves on to the next", async () => {
  const { fetch } = server();
  const list = new Playlist<Item>(range(5), { fetch });
  list.next();
  list.remove(2);
  assert.equal((await list.current())!.id, 3);
  list.remove(1); // before the shown one: it stays shown
  assert.equal(list.currentId, 3);
  list.last();
  list.skip(5);
  assert.equal(list.currentId, 3); // looping: from the start again
  assert.equal(list.failed, 1);
  assert.equal(list.length, 2);
});

test("mixing from the shown image and back", async () => {
  const { fetch } = server();
  const list = new Playlist<Item>(range(10), { fetch, seed: 9 });
  list.next();
  list.next();
  list.setMixed(true);
  assert.equal(list.index, 0);
  assert.equal(list.currentId, 3);
  list.next();
  const id = list.currentId!;
  list.setMixed(false);
  assert.equal(list.currentId, id);
  assert.deepEqual(list.ids, range(10));
});

test("a failed block is fetched again", async () => {
  let fail = true;
  const fetch = async (ids: number[]) => {
    if (fail) throw new Error("offline");
    return Object.fromEntries(ids.map((id) => [String(id), { id }]));
  };
  const list = new Playlist<Item>(range(3), { fetch });
  await assert.rejects(list.current(), /offline/);
  fail = false;
  assert.equal((await list.current())!.id, 1);
});

test("the selection plays in the order of the grid", () => {
  assert.deepEqual(inGridOrder([9, 3, 7, 100, 3], [1, 3, 5, 7, 9]), [3, 7, 9, 100]);
});
