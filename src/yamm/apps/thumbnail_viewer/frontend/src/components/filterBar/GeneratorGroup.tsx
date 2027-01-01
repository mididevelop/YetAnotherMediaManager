import { formatCount } from "@yamm/ui";
import { useEffect, useState } from "react";
import { promptApi } from "../../api";
import { parseNumber } from "../../generator";
import type { Filters, GeneratorStats } from "../../types";
import { BoundInput } from "./BoundInput";
import { MenuRow, Range } from "./FilterMenu";
import { selectClass } from "./options.ts";

const bound = (values: GeneratorStats["steps"], pick: (a: number, b: number) => number) =>
  values.length ? String(values.map((v) => Number(v.value)).reduce(pick)) : "";

const shown = (value: number | null) => (value === null ? "" : String(value));

/**
 * The section "Generator" of the menu "Prompt": model, sampler, steps and CFG scale of the
 * images' prompts. Its choices are loaded when the menu is opened.
 */
export function GeneratorGroup({ filters, onChange }: { filters: Filters; onChange: (patch: Partial<Filters>) => void }) {
  const [stats, setStats] = useState<GeneratorStats | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    promptApi
      .generators()
      .then((s) => current && setStats(s))
      .catch((e: Error) => current && setError(e.message));
    return () => {
      current = false;
    };
  }, []);

  const select = (key: "promptModel" | "promptSampler", label: string, all: string, values: GeneratorStats["model"]) => {
    const current = filters[key];
    const known = values.some((v) => v.value === current);
    return (
      <MenuRow label={label}>
        <select
          value={current ?? ""}
          onChange={(e) => onChange({ [key]: e.target.value || null })}
          aria-label={label}
          className={selectClass(current !== null)}
        >
          <option value="">{all}</option>
          {current !== null && !known && <option value={current}>{current}</option>}
          {values.map((v) => (
            <option key={String(v.value)} value={String(v.value)}>
              {v.value} ({formatCount(v.images)})
            </option>
          ))}
        </select>
      </MenuRow>
    );
  };

  const range = (label: string, from: "stepsFrom" | "cfgFrom", to: "stepsTo" | "cfgTo", values: GeneratorStats["steps"]) => (
    <MenuRow label={label}>
      <Range label={label}>
        <BoundInput
          value={filters[from]}
          shown={shown(filters[from])}
          parse={parseNumber}
          placeholder={bound(values, Math.min) || "von"}
          label={`${label} von`}
          onChange={(v) => onChange({ [from]: v })}
        />
        <BoundInput
          value={filters[to]}
          shown={shown(filters[to])}
          parse={parseNumber}
          placeholder={bound(values, Math.max) || "bis"}
          label={`${label} bis`}
          onChange={(v) => onChange({ [to]: v })}
        />
      </Range>
    </MenuRow>
  );

  return (
    <div role="group" aria-label="Generator" className="mt-1 flex flex-col gap-2 border-t border-neutral-800 pt-3">
      <span className="text-neutral-300">
        🎛 Generator
        {error && <span className="ml-2 text-red-300">{error}</span>}
        {!stats && !error && <span className="ml-2 text-neutral-500">lädt …</span>}
      </span>
      {stats && (
        <>
          {select("promptModel", "Modell", "alle Modelle", stats.model)}
          {select("promptSampler", "Sampler", "alle Sampler", stats.sampler)}
          {range("Steps", "stepsFrom", "stepsTo", stats.steps)}
          {range("CFG", "cfgFrom", "cfgTo", stats.cfg)}
        </>
      )}
    </div>
  );
}
