/** Letters and name order shared by the artist overview and the tree groups (spec: baum-gruppen). */

/** the groups by first letter: digits and other signs, then A to Z */
export const LETTERS = ["#", ..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"];

const bare = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** `label` lower case, without accents and a leading "the " (sorting and letters go by it). */
export const sortable = (label: string) => bare(label.trim()).replace(/^the\s+/, "");

/** `text` lower case, without accents, spaces and signs: "Studio Kuma" → "studiokuma". */
export const searchKey = (text: string) => bare(text).replace(/[^\p{L}\p{N}]/gu, "");

/** Compares two sortable keys: case and accents ignored, numbers by value. */
export const compareSortable = (a: string, b: string) =>
  a.localeCompare(b, "de", { sensitivity: "base", numeric: true });

/** The group of a name: A–Z by the first letter (without "the "), else "#". */
export function letterOf(label: string): string {
  const first = sortable(label).charAt(0).toUpperCase();
  return first >= "A" && first <= "Z" ? first : "#";
}
