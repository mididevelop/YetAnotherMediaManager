import type { CatalogImage } from "./types";

/** Short label and explanation of a damaged file; `null` when the file is fine. */
export function describeDamage(image: Pick<CatalogImage, "file_damage" | "file_error">) {
  if (image.file_damage === "truncated") {
    return {
      label: "beschädigt",
      text: "Die Datei ist abgeschnitten (ihr Ende fehlt); der fehlende Teil erscheint grau.",
    };
  }
  if (image.file_damage === "unreadable") {
    return { label: "nicht lesbar", text: `Die Datei kann nicht gelesen werden: ${image.file_error ?? "unbekannter Fehler"}` };
  }
  return null;
}

/** What can be done about a damaged file (tooltip and lightbox). */
export const DAMAGE_HINT =
  "Abgeschnittene Dateien reparieren (Auswahl → Dateien), behalten, löschen, aus dem Katalog entfernen oder die Datei außerhalb von YAMM durch eine heile ersetzen – die nächste Prüfung hebt die Markierung dann auf.";
