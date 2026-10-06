import { catalogApi } from "./api";

const plural = (n: number, one: string, many: string) => `${n.toLocaleString("de-DE")} ${n === 1 ? one : many}`;

/** "a, b und c" */
function join(parts: string[]): string {
  return parts.length < 2 ? (parts[0] ?? "") : `${parts.slice(0, -1).join(", ")} und ${parts[parts.length - 1]}`;
}

/** The files by type, e.g. "2 Bilder, 1 Prompt-Datei (JSON) und 2 XMP-Dateien"; only types present. */
export function describeFiles(paths: string[]): string {
  const lower = paths.map((p) => p.toLowerCase());
  const xmp = lower.filter((p) => p.endsWith(".xmp")).length;
  const json = lower.filter((p) => p.endsWith(".json")).length;
  const images = paths.length - xmp - json;
  const parts = [
    images ? plural(images, "Bild", "Bilder") : null,
    json ? plural(json, "Prompt-Datei (JSON)", "Prompt-Dateien (JSON)") : null,
    xmp ? plural(xmp, "XMP-Datei", "XMP-Dateien") : null,
  ].filter((p): p is string => p !== null);
  return join(parts) || "keine Dateien";
}

/**
 * Ask before deleting images: the dialog names exactly the files that would be moved
 * into the trash folder (asked from the server). False when cancelled.
 */
export async function confirmDelete(imageIds: number[]): Promise<boolean> {
  const preview = await catalogApi.deletePreview(imageIds);
  const lines = [
    `${plural(preview.images, "Bild", "Bilder")} löschen?`,
    "",
    `In den Papierkorb-Ordner verschoben werden: ${describeFiles(preview.files)}.`,
  ];
  if (preview.missing.length) {
    lines.push(
      preview.missing.length === 1
        ? "1 Bild fehlt bereits – von ihm werden nur die Begleitdateien verschoben."
        : `${preview.missing.length} Bilder fehlen bereits – von ihnen werden nur die Begleitdateien verschoben.`,
    );
  }
  lines.push("Die Bilder werden aus dem Katalog entfernt.");
  return window.confirm(lines.join("\n"));
}
