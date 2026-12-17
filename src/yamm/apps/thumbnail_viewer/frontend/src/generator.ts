/** Generator settings of the prompts in the catalog filter (model, sampler, steps, CFG), free of React. */

import type { Filters } from "./types";

type GeneratorFilters = Pick<Filters, "promptModel" | "promptSampler" | "stepsFrom" | "stepsTo" | "cfgFrom" | "cfgTo">;

const num = (v: number) => String(Number(v.toFixed(2)));

/** A range as text: "20 – 30", "≥ 20", "≤ 30" (`null`: not set). */
export function rangeText(low: number | null, high: number | null): string | null {
  if (low === null && high === null) return null;
  if (low !== null && high !== null) return low === high ? num(low) : `${num(low)} – ${num(high)}`;
  return low !== null ? `≥ ${num(low)}` : `≤ ${num(high!)}`;
}

export interface GeneratorPart {
  key: string;
  label: string;
  clear: Partial<Filters>;
}

/** The generator settings of the filter that are set, as removable parts. */
export function generatorParts(f: GeneratorFilters): GeneratorPart[] {
  const parts: GeneratorPart[] = [];
  if (f.promptModel) parts.push({ key: "promptModel", label: `🎛 ${f.promptModel}`, clear: { promptModel: null } });
  if (f.promptSampler) parts.push({ key: "promptSampler", label: `Sampler ${f.promptSampler}`, clear: { promptSampler: null } });
  const steps = rangeText(f.stepsFrom, f.stepsTo);
  if (steps) parts.push({ key: "steps", label: `Steps ${steps}`, clear: { stepsFrom: null, stepsTo: null } });
  const cfg = rangeText(f.cfgFrom, f.cfgTo);
  if (cfg) parts.push({ key: "cfg", label: `CFG ${cfg}`, clear: { cfgFrom: null, cfgTo: null } });
  return parts;
}

/** Whether any generator setting narrows the filter. */
export const hasGenerator = (f: GeneratorFilters) => generatorParts(f).length > 0;

/** Read a typed number (`,` as decimal point); `null`: empty or not readable. */
export function parseNumber(text: string): number | null {
  const value = Number(text.trim().replace(",", "."));
  return text.trim() && Number.isFinite(value) && value >= 0 ? value : null;
}

/** The filter patch that shows the images of one value of a setting (statistics → catalog). */
export function settingFilter(dimension: "model" | "sampler" | "steps" | "cfg", value: string | number): Partial<Filters> {
  switch (dimension) {
    case "model":
      return { promptModel: String(value) };
    case "sampler":
      return { promptSampler: String(value) };
    case "steps":
      return { stepsFrom: Number(value), stepsTo: Number(value) };
    case "cfg":
      return { cfgFrom: Number(value), cfgTo: Number(value) };
  }
}
