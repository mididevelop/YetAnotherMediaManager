import type { ImageEdit } from "../../types";

/** Short German text of an edit, for the notice after editing several images. */
export function describeEdit(change: ImageEdit): string {
  const parts: string[] = [];
  if (change.rating !== undefined) parts.push(change.rating ? `Bewertung ${"★".repeat(change.rating)}` : "Bewertung entfernt");
  if (change.rejected !== undefined) parts.push(change.rejected ? "Abgelehnt" : "Ablehnung aufgehoben");
  if (change.add_labels?.length || change.remove_labels?.length) parts.push("Farbmarken geändert");
  if (parts.length === 0) parts.push("Metadaten geändert");
  return parts.join(", ");
}
