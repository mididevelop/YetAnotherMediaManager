import { createElement } from "react";
import { createRoot } from "react-dom/client";
import { DeleteDialog, type DeleteChoice } from "./components/DeleteDialog";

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
 * into the trash folder (asked from the server) and, for upscaled images, offers
 * "Original mit löschen". `null` when cancelled.
 */
export function confirmDelete(imageIds: number[]): Promise<DeleteChoice | null> {
  return new Promise((resolve) => {
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    const close = (choice: DeleteChoice | null) => {
      root.unmount();
      host.remove();
      resolve(choice);
    };
    root.render(createElement(DeleteDialog, { imageIds, onClose: close, describeFiles }));
  });
}
