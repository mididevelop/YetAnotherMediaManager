import { useFeature } from "../../catalog";
import type { Filters } from "../../types";
import { FilterMenu, MenuRow, Segments } from "./FilterMenu";
import { GeneratorGroup } from "./GeneratorGroup";
import { PRESENCE, SUGGESTION_PRESENCE } from "./options.ts";
import { VariantsRow } from "./VariantsRow";

/** "Prompt ▾": with or without prompt, converted prompt and variants, and the generator settings. */
export function PromptMenu({
  filters,
  count,
  onChange,
}: {
  filters: Filters;
  count: number;
  onChange: (patch: Partial<Filters>) => void;
}) {
  // converted prompts come from the image model
  const captioner = useFeature("captioner");
  return (
    <FilterMenu
      label="Prompt"
      count={count}
      title="Mit oder ohne Prompt, alternativer Prompt, Varianten und Generator (Modell, Sampler, Steps, CFG)"
    >
      <MenuRow label="Prompt">
        <Segments
          label="Prompt vorhanden"
          value={filters.hasPrompt}
          base="any"
          options={PRESENCE}
          onChange={(hasPrompt) => onChange({ hasPrompt })}
        />
      </MenuRow>
      {captioner && (
        <MenuRow
          label="⇄ Alternative"
          title="Alternativer Prompt: für SDXL, Midjourney oder Flux umgewandelt (⇄ auf der Kachel)"
        >
          <Segments
            label="Umgewandelte Prompts (⇄)"
            value={filters.hasSuggestion}
            base="any"
            options={SUGGESTION_PRESENCE}
            onChange={(hasSuggestion) => onChange({ hasSuggestion })}
          />
        </MenuRow>
      )}
      <VariantsRow filters={filters} onChange={onChange} />
      <GeneratorGroup filters={filters} onChange={onChange} />
    </FilterMenu>
  );
}
