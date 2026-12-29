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
    hint: "Prompts, Bildmodell (Beschreiben, Tag-Vorschläge, Themennamen, Prompt umwandeln), Ordner aufteilen, Hotfolder, GIFs zusammenführen und Videos hochskalieren – ohne Filter nach Kamera und Objektiv.",
  },
  {
    kind: "digital_art",
    label: "Digital Art",
    symbol: "✎",
    hint: "Ordner aufteilen, Hotfolder, GIFs zusammenführen, Videos hochskalieren und der Tab „Namen“: Artists, Serien und Personen aus Datei- und Ordnernamen werden zu Tags – ohne Prompts, Bildmodell und Kamerafilter.",
  },
  {
    kind: "photo",
    label: "Fotografie",
    symbol: "◉",
    hint: "Filter nach Kamera und Objektiv, RAW-Dateien, Karte der Aufnahmeorte (GPS) – ohne Prompts, Bildmodell, Ordner aufteilen, Hotfolder und GIFs zusammenführen.",
  },
  {
    kind: "mixed",
    label: "Gemischt",
    symbol: "",
    hint: "Alle Funktionen außer Videos hochskalieren: Prompts, Bildmodell, Ordner aufteilen, Hotfolder, GIFs zusammenführen, Tags aus Namen, Kamerafilter und Karte.",
  },
];

/** The UI's description of `kind`. */
export function kindInfo(kind: CatalogKind): KindInfo {
  return CATALOG_KINDS.find((k) => k.kind === kind) ?? CATALOG_KINDS[CATALOG_KINDS.length - 1];
}
