/** Pure helpers of the tab "Namen". */

import type { CatalogName, NameKind, NameState } from "./types/index.ts";

export const KIND_LABELS: Record<NameKind, string> = {
  artist: "Artist",
  series: "Serie",
  character: "Person",
  other: "Sonstiges",
};

export const STATE_LABELS: Record<NameState, string> = {
  proposed: "Vorgeschlagen",
  approved: "Freigegeben",
  ignored: "Ignoriert",
};

/** Why a proposed name should be looked at before it is approved (`null`: it is clear). */
export function doubt(name: CatalogName): string | null {
  if (name.state !== "proposed") return null;
  if (name.similar) return `ähnlich wie der vorhandene Tag „${name.tag}“`;
  if (name.takes_over) return `der vorhandene Tag „${name.takes_over}“ geht darin auf`;
  if (name.kind === "other") return "Tag ohne Serie: zählt überall, wo das Wort vorkommt";
  if (name.kind === "series" && name.anywhere && name.elsewhere > 0 && !/[\s_-]/.test(name.label.trim()))
    return "einzelnes Wort, das auch außerhalb seines Ordners zählt";
  return null;
}

export interface NameQuery {
  state: NameState;
  kind: NameKind | "";
  text: string;
  /** only names with a doubt */
  check: boolean;
}

/** The names the query selects, sorted by their tag. */
export function selectNames(names: readonly CatalogName[], query: NameQuery): CatalogName[] {
  const text = query.text.trim().toLowerCase();
  return names
    .filter(
      (n) =>
        n.state === query.state &&
        (!query.kind || n.kind === query.kind) &&
        (!query.check || doubt(n) !== null) &&
        (!text || [n.label, n.tag, ...n.spellings].some((w) => w.toLowerCase().includes(text))),
    )
    .sort((a, b) => a.tag.localeCompare(b.tag, "de", { sensitivity: "base" }));
}

/** The spellings typed into one field, separated by commas. */
export function parseSpellings(text: string): string[] {
  return [...new Set(text.split(",").map((w) => w.trim()).filter(Boolean))];
}
