/** Small building blocks shared by the parts of the catalog dialog. */

import type { ReactNode } from "react";
import { CATALOG_KINDS, kindInfo } from "../../catalogKinds";
import type { CatalogKind } from "../../types";

export const FALLBACK_COLOR = "#64748b";

export function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" }) : "–";
}

/** A titled group of settings inside a tab. */
export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2" aria-label={title}>
      <h4 className="text-[11px] font-semibold tracking-wider text-neutral-500 uppercase">{title}</h4>
      {children}
    </section>
  );
}

/** A checkbox with its label and a short explanation below. */
export function Toggle({
  checked,
  onChange,
  label,
  hint,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  hint: string;
}) {
  return (
    <label className="flex items-start gap-2">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-0.5" />
      <span>
        {label}
        <span className="block text-xs text-neutral-500">{hint}</span>
      </span>
    </label>
  );
}

/** The three catalog types as buttons, with a line on what the chosen one shows and hides. */
export function KindPicker({ value, onChange }: { value: CatalogKind; onChange: (kind: CatalogKind) => void }) {
  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Katalogtyp">
        <span className="mr-1 text-xs text-neutral-400">Katalogtyp</span>
        {CATALOG_KINDS.map(({ kind, label, symbol }) => (
          <button
            key={kind}
            type="button"
            aria-pressed={value === kind}
            onClick={() => value !== kind && onChange(kind)}
            className={`rounded-md border px-2.5 py-1 text-xs ${
              value === kind
                ? "border-sky-500 bg-sky-600/30 text-white"
                : "border-neutral-700 text-neutral-300 hover:bg-neutral-800"
            }`}
          >
            {symbol && <span className="mr-1">{symbol}</span>}
            {label}
          </button>
        ))}
      </div>
      <p className="text-xs text-neutral-500">{kindInfo(value).hint}</p>
    </div>
  );
}
