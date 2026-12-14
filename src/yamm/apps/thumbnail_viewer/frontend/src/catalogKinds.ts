import type { CatalogKind } from "./types";

/** How the UI names and marks the catalog types (`specs/katalogtyp.md`). */
export interface KindInfo {
  kind: CatalogKind;
  label: string;
  /** Small sign next to the catalog name (none for "Gemischt"). */
  symbol: string;
  /** What the type shows and hides. */
  hint: string;
}

export const CATALOG_KINDS: readonly KindInfo[] = [
  {
    kind: "generative",
    label: "KI-Bilder",
    symbol: "✦",
    hint: "Prompts, Ordner aufteilen, Hotfolder und GIFs zusammenführen – ohne Filter nach Kamera und Objektiv.",
  },
  {
    kind: "digital_art",
    label: "Digital Art",
    symbol: "✎",
    hint: "Wie KI-Bilder, dazu der Tab „Namen“: Artists, Serien und Personen aus Datei- und Ordnernamen werden zu Tags.",
  },
  {
    kind: "photo",
    label: "Fotografie",
    symbol: "◉",
    hint: "Filter nach Kamera und Objektiv – ohne Prompts, Ordner aufteilen, Hotfolder und GIFs zusammenführen.",
  },
  {
    kind: "mixed",
    label: "Gemischt",
    symbol: "",
    hint: "Alle Funktionen: Prompts, Ordner aufteilen, Hotfolder, GIFs zusammenführen, Tags aus Namen und Kamerafilter.",
  },
];

/** The UI's description of `kind`. */
export function kindInfo(kind: CatalogKind): KindInfo {
  return CATALOG_KINDS.find((k) => k.kind === kind) ?? CATALOG_KINDS[CATALOG_KINDS.length - 1];
}
