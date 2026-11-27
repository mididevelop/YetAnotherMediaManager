import { kindInfo } from "../catalogKinds";
import type { CatalogKind } from "../types";

/** The sign of a catalog type next to its name (nothing for "Gemischt"). */
export function KindSign({ kind }: { kind: CatalogKind }) {
  const info = kindInfo(kind);
  if (!info.symbol) return null;
  return (
    <span className="text-xs text-neutral-400" title={`Katalogtyp: ${info.label}`} aria-label={`Katalogtyp ${info.label}`}>
      {info.symbol}
    </span>
  );
}
