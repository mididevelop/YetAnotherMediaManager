import { useState } from "react";
import { loadValue, save } from "../../storage";
import type { Artist, Filters } from "../../types";
import { NameInput } from "./NameInput";
import { SearchInput } from "./SearchInput";
import { SEARCH_SCOPES, type SearchScope } from "./searchScope.ts";

const SCOPE_KEY = "yamm.thumbnails.searchScope";

/** The scope the field starts with: the last one chosen, as far as it is offered. */
export function useSearchScope(offered: SearchScope[]): [SearchScope, (scope: SearchScope) => void] {
  const [chosen, setChosen] = useState<SearchScope>(() => loadValue<SearchScope>(SCOPE_KEY, "text"));
  function choose(scope: SearchScope) {
    setChosen(scope);
    save(SCOPE_KEY, scope);
  }
  return [offered.includes(chosen) ? chosen : "text", choose];
}

/**
 * The one text field of the filter bar: what it searches is chosen in front of it. The
 * texts of the other scopes still apply and show as chips.
 */
export function SearchField({
  scope,
  offered,
  onScope,
  filters,
  onChange,
  names,
  onAddName,
  onRemoveLastName,
}: {
  scope: SearchScope;
  offered: SearchScope[];
  onScope: (scope: SearchScope) => void;
  filters: Filters;
  onChange: (patch: Partial<Filters>) => void;
  /** the chosen artists, works and characters */
  names: string[];
  onAddName: (card: Artist) => void;
  onRemoveLastName: () => void;
}) {
  // choosing a scope goes on to its field
  const [switched, setSwitched] = useState(false);
  const field = "min-w-0 flex-1 rounded-l-none";
  return (
    <span role="search" className="flex w-full sm:w-auto sm:min-w-56 sm:flex-1">
      <select
        value={scope}
        onChange={(e) => {
          setSwitched(true);
          onScope(e.target.value as SearchScope);
        }}
        aria-label="Suchen in"
        title="Worin gesucht wird; mehrere Suchen gelten zusammen"
        className="rounded-l-md border border-r-0 border-neutral-700 bg-neutral-800 px-1.5 py-1 text-xs text-neutral-200"
      >
        {SEARCH_SCOPES.filter((s) => offered.includes(s.value)).map((s) => (
          <option key={s.value} value={s.value}>
            {s.label}
          </option>
        ))}
      </select>
      {scope === "text" && (
        <SearchInput
          key="text"
          value={filters.filename}
          onChange={(filename) => onChange({ filename })}
          placeholder="Name oder Text enthält …"
          label="Name oder Text enthält"
          title="Dateiname, Titel, Beschreibung, Urheber, Herausgeber, Rechte oder Notizen"
          className={field}
          autoFocus={switched}
        />
      )}
      {scope === "content" && (
        <SearchInput
          key="content"
          value={filters.content}
          onChange={(content) => onChange({ content, contentLike: null })}
          placeholder="z. B. Hund am Strand"
          label="Bildinhalt"
          title="Inhaltssuche: findet Bilder nach einer Beschreibung ihres Inhalts (auch auf Englisch), passendste zuerst; die übrigen Filter gelten weiter"
          className={field}
          autoFocus={switched}
        />
      )}
      {scope === "prompt" && (
        <SearchInput
          key="prompt"
          value={filters.prompt}
          onChange={(prompt) => onChange({ prompt })}
          placeholder="Prompt enthält …"
          label="Prompt enthält"
          title='Volltextsuche in den Prompts: Wörter, "Phrase", or, -ausschließen; ein Tag-Name oder Synonym findet auch die anderen Wörter des Tags (Terrasse → veranda)'
          className={field}
          autoFocus={switched}
        />
      )}
      {scope === "name" && (
        <NameInput chosen={names} onAdd={onAddName} onRemoveLast={onRemoveLastName} autoFocus={switched} />
      )}
    </span>
  );
}
