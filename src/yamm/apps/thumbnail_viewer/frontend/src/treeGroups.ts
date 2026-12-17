/**
 * Letter groups of long tree levels (spec: baum-gruppen): a level with many children shows
 * groups A–Z ("#" first), a too big group is split into blocks named like a dictionary
 * ("Co – Cz"). Pure, no React.
 */

import { compareSortable, LETTERS, letterOf, sortable } from "./letters.ts";

/** a level is grouped from this many children on */
export const GROUP_FROM = 40;
/** a group holds at most this many entries, more are split into blocks */
export const BLOCK_MAX = 60;
/** fewer groups than this are no help: the level stays flat */
const MIN_GROUPS = 3;

export interface TreeGroup<T> {
  /** unique within the level: the letter, or the start of a block */
  key: string;
  /** what the row shows: "A" or "Co – Cz" */
  label: string;
  entries: T[];
}

interface Keyed<T> {
  entry: T;
  key: string;
}

/** Number of leading characters `a` and `b` share. */
function shared(a: string, b: string): number {
  let i = 0;
  while (i < a.length && i < b.length && a[i] === b[i]) i++;
  return i;
}

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** `items` (sorted) split into equal blocks of at most `BLOCK_MAX`, named by their shortest prefixes. */
function blocks<T>(items: Keyed<T>[]): TreeGroup<T>[] {
  const count = Math.ceil(items.length / BLOCK_MAX);
  const parts: Keyed<T>[][] = [];
  for (let i = 0; i < count; i++) {
    parts.push(items.slice(Math.round((i * items.length) / count), Math.round(((i + 1) * items.length) / count)));
  }
  // a boundary needs as many characters as tell the last key of a block from the next first
  const cuts = parts.slice(1).map((part, i) => {
    const before = parts[i].at(-1)?.key ?? "";
    return shared(before, part[0].key) + 1;
  });
  return parts.map((part, i) => {
    const first = part[0].key;
    const last = part.at(-1)?.key ?? first;
    const startLength = i > 0 ? cuts[i - 1] : (cuts[0] ?? 1);
    const endLength = i < cuts.length ? cuts[i] : (cuts.at(-1) ?? 1);
    const start = capital(first.slice(0, startLength));
    const end = capital(last.slice(0, endLength));
    return { key: start, label: start === end ? start : `${start} – ${end}`, entries: part.map((p) => p.entry) };
  });
}

/**
 * The groups of a tree level, or `null` when it stays flat (fewer than `GROUP_FROM`
 * entries, or fewer than three letters and no block). In groups the entries are sorted by name, a
 * leading "the " and accents left out.
 */
export function groupEntries<T>(entries: readonly T[], labelOf: (entry: T) => string): TreeGroup<T>[] | null {
  if (entries.length < GROUP_FROM) return null;
  const sorted = entries
    .map((entry) => ({ entry, key: sortable(labelOf(entry)) }))
    .sort((a, b) => compareSortable(a.key, b.key));
  const byLetter = new Map<string, Keyed<T>[]>();
  for (const item of sorted) {
    const letter = letterOf(item.key);
    byLetter.set(letter, [...(byLetter.get(letter) ?? []), item]);
  }
  const letters = LETTERS.filter((l) => byLetter.has(l));
  let groups: TreeGroup<T>[];
  let split = false;
  if (letters.length === 1) {
    split = true;
    groups = blocks(sorted);
  } else {
    groups = letters.flatMap((letter) => {
      const items = byLetter.get(letter) ?? [];
      if (items.length <= BLOCK_MAX) return [{ key: letter, label: letter, entries: items.map((i) => i.entry) }];
      split = true;
      // "#" holds digits and other signs alike: its blocks keep the "#" in front
      return blocks(items).map((b) => (letter === "#" ? { ...b, key: `#${b.key}`, label: `# ${b.label}` } : b));
    });
  }
  // the keys must be unique (equal names after dropping "the " can meet at a boundary)
  const seen = new Set<string>();
  for (const group of groups) {
    let key = group.key;
    for (let n = 2; seen.has(key); n++) key = `${group.key}~${n}`;
    seen.add(key);
    group.key = key;
  }
  // blocks always help (a group was too big); a few letters alone do not
  return !split && groups.length < MIN_GROUPS ? null : groups;
}

/** The group holding `entry` (by `contains`: the entry itself or one below it). */
export function groupOf<T>(groups: readonly TreeGroup<T>[], contains: (entry: T) => boolean): TreeGroup<T> | undefined {
  return groups.find((g) => g.entries.some(contains));
}

/** The storage key of a group: the path of its level, "#", its key. */
export const groupId = (levelPath: string, groupKey: string) => `${levelPath}#${groupKey}`;

/** Groups of the same entries are computed once (the tree's arrays stay the same between renders). */
export function cachedGroups<T>(
  cache: WeakMap<readonly T[], TreeGroup<T>[] | null>,
  entries: readonly T[],
  labelOf: (entry: T) => string,
): TreeGroup<T>[] | null {
  let groups = cache.get(entries);
  if (groups === undefined) {
    groups = groupEntries(entries, labelOf);
    cache.set(entries, groups);
  }
  return groups;
}
