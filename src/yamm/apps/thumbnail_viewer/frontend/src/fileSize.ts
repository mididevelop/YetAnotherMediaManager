/** File sizes of the filter "Dateigröße" (`specs/dateigroesse.md`), free of React and the DOM. */

import type { Filters } from "./types";

const UNITS = ["B", "KB", "MB", "GB", "TB"];
const format = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 2, useGrouping: false });

/** Bytes with their unit: `50 MB`, `1,5 GB`. */
export function formatSize(bytes: number): string {
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < UNITS.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${format.format(value)} ${UNITS[unit]}`;
}

/** Read a typed size as bytes: `50` (MB), `500 KB`, `1,5 GB`; `null`: not a size. */
export function parseSize(text: string): number | null {
  const match = /^(\d+(?:[.,]\d+)?)\s*([kmgt]?b?)$/i.exec(text.trim());
  if (!match) return null;
  const letter = match[2].toUpperCase();
  const unit = letter === "" ? 2 : letter === "B" ? 0 : UNITS.indexOf(`${letter[0]}B`);
  return Math.round(Number(match[1].replace(",", ".")) * 1024 ** unit);
}

/** The size range as text: "≥ 50 MB", "1 MB – 5 MB" (`null`: not set). */
export function describeSizeRange({ sizeFrom, sizeTo }: Pick<Filters, "sizeFrom" | "sizeTo">): string | null {
  if (sizeFrom !== null && sizeTo !== null) return `${formatSize(sizeFrom)} – ${formatSize(sizeTo)}`;
  if (sizeFrom !== null) return `≥ ${formatSize(sizeFrom)}`;
  return sizeTo !== null ? `≤ ${formatSize(sizeTo)}` : null;
}
