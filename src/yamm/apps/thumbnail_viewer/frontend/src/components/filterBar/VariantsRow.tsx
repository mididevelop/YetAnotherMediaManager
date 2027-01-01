import type { Filters } from "../../types";
import { MenuRow, Segments } from "./FilterMenu";

/** Only images of a variant group: in the menu "Prompt", or "Datei" in catalogs without prompts. */
export function VariantsRow({ filters, onChange }: { filters: Filters; onChange: (patch: Partial<Filters>) => void }) {
  return (
    <MenuRow
      label="≠ Varianten"
      title="Bilder einer Variantengruppe (≠) oder aus einem Varianten-Ordner: der Duplikat-Scan meldet sie nicht untereinander"
    >
      <Segments
        label="Varianten"
        value={filters.variants ? "only" : "all"}
        base="all"
        options={[
          { value: "all", short: "egal" },
          { value: "only", short: "nur Varianten" },
        ]}
        onChange={(v) => onChange({ variants: v === "only" })}
      />
    </MenuRow>
  );
}
