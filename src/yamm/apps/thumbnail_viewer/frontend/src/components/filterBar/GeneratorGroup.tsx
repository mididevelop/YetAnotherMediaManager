import { formatCount } from "@yamm/ui";
import { useEffect, useState } from "react";
import { promptApi } from "../../api";
import { hasGenerator, parseNumber } from "../../generator";
import { loadValue, save } from "../../storage";
import type { Filters, GeneratorStats } from "../../types";
import { selectClass } from "./options.ts";

const GENERATOR_KEY = "yamm.thumbnails.generatorFilters";

/** A bound of a range: typed freely, applied on Enter or when leaving the field. */
function NumberInput({ value, label, placeholder, onChange }: { value: number | null; label: string; placeholder: string; onChange: (value: number | null) => void }) {
  const shown = value === null ? "" : String(value);
  const [text, setText] = useState(shown);
  useEffect(() => setText(shown), [shown]);

  function apply() {
    const parsed = parseNumber(text);
    if (!text.trim()) {
      if (value !== null) onChange(null);
    } else if (parsed === null) {
      setText(shown);
    } else if (parsed !== value) {
      onChange(parsed);
    }
  }

  return (
    <input
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={apply}
      onKeyDown={(e) => e.key === "Enter" && apply()}
      placeholder={placeholder}
      aria-label={label}
      inputMode="decimal"
      className={`w-14 rounded-md border bg-neutral-950 px-1.5 py-0.5 text-xs ${value !== null ? "border-sky-600" : "border-neutral-700"}`}
    />
  );
}

const bound = (values: GeneratorStats["steps"], pick: (a: number, b: number) => number) =>
  values.length ? String(values.map((v) => Number(v.value)).reduce(pick)) : "";

/**
 * The foldable group "Generator": model, sampler, steps and CFG scale of the images'
 * prompts. Its choices are loaded when it is opened.
 */
export function GeneratorGroup({ filters, onChange }: { filters: Filters; onChange: (patch: Partial<Filters>) => void }) {
  const [open, setOpen] = useState(() => loadValue(GENERATOR_KEY, false));
  const [stats, setStats] = useState<GeneratorStats | null>(null);
  const [error, setError] = useState<string | null>(null);
  const set = hasGenerator(filters);

  useEffect(() => {
    if (!open || stats) return;
    let current = true;
    promptApi
      .generators()
      .then((s) => current && setStats(s))
      .catch((e: Error) => current && setError(e.message));
    return () => {
      current = false;
    };
  }, [open, stats]);

  function toggle() {
    setOpen(!open);
    save(GENERATOR_KEY, !open);
  }

  const select = (key: "promptModel" | "promptSampler", label: string, all: string, values: GeneratorStats["model"]) => {
    const current = filters[key];
    const known = values.some((v) => v.value === current);
    return (
      <select
        value={current ?? ""}
        onChange={(e) => onChange({ [key]: e.target.value || null })}
        aria-label={label}
        className={selectClass(current !== null, "max-w-48")}
      >
        <option value="">{all}</option>
        {current !== null && !known && <option value={current}>{current}</option>}
        {values.map((v) => (
          <option key={String(v.value)} value={String(v.value)}>
            {v.value} ({formatCount(v.images)})
          </option>
        ))}
      </select>
    );
  };

  return (
    <div role="group" aria-label="Generator" className="flex w-full flex-wrap items-center gap-x-3 gap-y-1.5">
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        className={`flex items-center gap-1 text-xs ${set ? "text-sky-200" : "text-neutral-400"} hover:text-neutral-200`}
        title="Filter nach Modell, Sampler, Steps und CFG aus den Prompts der Bilder"
      >
        <span aria-hidden="true" className="inline-block w-2.5 text-[0.6rem]">{open ? "▼" : "▶"}</span>
        🎛 Generator
      </button>
      {open && error && <span className="text-xs text-red-300">{error}</span>}
      {open && !stats && !error && <span className="text-xs text-neutral-500">lädt …</span>}
      {open && stats && (
        <>
          {select("promptModel", "Modell", "alle Modelle", stats.model)}
          {select("promptSampler", "Sampler", "alle Sampler", stats.sampler)}
          <span className="flex items-center gap-1 text-xs text-neutral-400" role="group" aria-label="Steps">
            Steps
            <NumberInput value={filters.stepsFrom} label="Steps von" placeholder={bound(stats.steps, Math.min)} onChange={(v) => onChange({ stepsFrom: v })} />
            –
            <NumberInput value={filters.stepsTo} label="Steps bis" placeholder={bound(stats.steps, Math.max)} onChange={(v) => onChange({ stepsTo: v })} />
          </span>
          <span className="flex items-center gap-1 text-xs text-neutral-400" role="group" aria-label="CFG">
            CFG
            <NumberInput value={filters.cfgFrom} label="CFG von" placeholder={bound(stats.cfg, Math.min)} onChange={(v) => onChange({ cfgFrom: v })} />
            –
            <NumberInput value={filters.cfgTo} label="CFG bis" placeholder={bound(stats.cfg, Math.max)} onChange={(v) => onChange({ cfgTo: v })} />
          </span>
        </>
      )}
    </div>
  );
}
