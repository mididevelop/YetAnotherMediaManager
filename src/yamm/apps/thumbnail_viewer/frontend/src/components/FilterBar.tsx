import { useFeature } from "../catalog";
import { type Artist, type Cameras, DEFAULT_FILTERS, type Filters, type RatingOp } from "../types";
import { artistName, workName } from "../filters";
import { menuCounts, moreChips } from "./filterBar/chips.ts";
import { FileMenu } from "./filterBar/FileMenu";
import { KIND_SIGN } from "./filterBar/NameInput";
import { RATING_OPS } from "./filterBar/options.ts";
import { PromptMenu } from "./filterBar/PromptMenu";
import { SearchField, useSearchScope } from "./filterBar/SearchField";
import { searchChips, type SearchScope } from "./filterBar/searchScope.ts";
import { ShotMenu } from "./filterBar/ShotMenu";
import { SortButtons } from "./filterBar/SortButtons";
import { ViewControls } from "./filterBar/ViewControls";
import { COLOR_LABELS } from "./labels";
import { Stars } from "./Stars";

interface Props {
  filters: Filters;
  /** Cameras and lenses of the catalog (their selects are hidden without any). */
  cameras?: Cameras | null;
  onChange: (patch: Partial<Filters>) => void;
  onReset: () => void;
  /** The filter "Zurücksetzen" returns to (default: the catalog's start filter). */
  defaults?: Filters;
  /** Show the series toggle and the sort order here (the catalog view has them above its grid). */
  viewControls?: boolean;
  /** Show the sort order as buttons at the end of the first row (the catalog). */
  sortButtons?: boolean;
  /** Tooltip of the series toggle (what stacking means here). */
  stackTitle?: string;
  /** Offer the search by content (the server can encode texts). */
  contentSearch?: boolean;
}

/**
 * The filter above the images: stars and colours, one text field and the menus "Prompt",
 * "Datei" and "Aufnahme" in one line, everything set below it as removable chips.
 */
export function FilterBar({
  filters,
  onChange,
  onReset,
  defaults = DEFAULT_FILTERS,
  cameras = null,
  viewControls = true,
  sortButtons = false,
  stackTitle,
  contentSearch = false,
}: Props) {
  // hidden by the catalog type; chips of a saved filter stay so they can be removed
  const prompts = useFeature("prompts");
  const exifFilters = useFeature("exif_filters");
  const nameTags = useFeature("name_tags");
  const offered: SearchScope[] = ["text"];
  if (contentSearch || filters.content.trim() !== "") offered.push("content");
  if (prompts) offered.push("prompt");
  if (nameTags) offered.push("name");
  const [scope, setScope] = useSearchScope(offered);
  const menuChips = moreChips(filters);
  const counts = menuCounts(menuChips, prompts);
  const chips = [...searchChips(filters, scope), ...menuChips];
  const active =
    filters.artists.length > 0 ||
    filters.works.length > 0 ||
    filters.tags.length > 0 ||
    filters.excludeTags.length > 0 ||
    filters.untagged ||
    filters.minRating > 0 ||
    filters.ratingOp !== defaults.ratingOp ||
    filters.colors.length > 0 ||
    filters.filename.trim() !== "" ||
    filters.content.trim() !== "" ||
    filters.prompt.trim() !== "" ||
    filters.contentLike !== null ||
    filters.folder ||
    filters.promptHash !== null ||
    filters.paths.length > 0 ||
    filters.similarTo !== null ||
    filters.series !== null ||
    filters.cluster !== null ||
    filters.album !== null ||
    filters.variantGroup !== null ||
    chips.length > 0;

  /**
   * A name from the field: artists into `artists`, works and characters into `works`; a
   * tag of the same path is dropped (it would stand twice).
   */
  function addName(card: Artist) {
    const path = card.tag_path;
    const same = (p: string) => p.toLowerCase() === path.toLowerCase();
    const field = card.kind === "artist" ? "artists" : "works";
    if (filters[field].some(same)) return;
    onChange({ [field]: [...filters[field], path], tags: filters.tags.filter((t) => !same(t)), untagged: false });
  }

  /** The chosen names in the order they were added per group: artists, then works. */
  const names = [...filters.artists, ...filters.works];

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
        <span className="flex items-center gap-1 text-neutral-400" role="group" aria-label="Bewertung">
          <select
            value={filters.ratingOp}
            onChange={(e) => onChange({ ratingOp: e.target.value as RatingOp })}
            aria-label="Vergleich der Sterne"
            title={RATING_OPS.find((o) => o.value === filters.ratingOp)?.title}
            className={`rounded-md border bg-neutral-950 px-1 py-0.5 text-xs ${filters.ratingOp === defaults.ratingOp ? "border-neutral-700" : "border-sky-600"}`}
          >
            {RATING_OPS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <Stars
            value={filters.minRating}
            onChange={(minRating) => onChange({ minRating })}
            title={(n, current) => (current ? "Sterne zurücksetzen" : `${n} Sterne`)}
          />
          {filters.ratingOp === "eq" && filters.minRating === 0 && (
            <span className="text-xs text-sky-300">unbewertet</span>
          )}
        </span>

        <span className="flex items-center gap-1" role="group" aria-label="Farblabels">
          {COLOR_LABELS.map((c) => {
            const on = filters.colors.includes(c.id);
            return (
              <button
                key={c.id}
                type="button"
                title={c.name}
                aria-pressed={on}
                onClick={() =>
                  onChange({ colors: on ? filters.colors.filter((x) => x !== c.id) : [...filters.colors, c.id] })
                }
                className={`size-4 rounded-full ${c.className} ${on ? "ring-2 ring-white" : "opacity-40 hover:opacity-80"}`}
              />
            );
          })}
          {filters.colors.length > 1 && (
            <button
              type="button"
              onClick={() => onChange({ colorMatch: filters.colorMatch === "all" ? "any" : "all" })}
              className="ml-1 rounded border border-neutral-700 px-1 text-[10px] text-neutral-300 hover:bg-neutral-800"
              title={filters.colorMatch === "all" ? "Bild hat alle gewählten Farben" : "Bild hat eine der gewählten Farben"}
              aria-label="Farben verknüpfen"
            >
              {filters.colorMatch === "all" ? "UND" : "ODER"}
            </button>
          )}
        </span>

        <SearchField
          scope={scope}
          offered={offered}
          onScope={setScope}
          filters={filters}
          onChange={onChange}
          names={names}
          onAddName={addName}
          onRemoveLastName={() =>
            onChange(filters.works.length > 0 ? { works: filters.works.slice(0, -1) } : { artists: filters.artists.slice(0, -1) })
          }
        />

        <span className="flex flex-wrap items-center gap-2">
          {prompts && <PromptMenu filters={filters} count={counts.prompt} onChange={onChange} />}
          <FileMenu filters={filters} count={counts.file} variants={!prompts} onChange={onChange} />
          {exifFilters && cameras && (
            <ShotMenu filters={filters} cameras={cameras} count={counts.shot} onChange={onChange} />
          )}
          {viewControls && <ViewControls filters={filters} onChange={onChange} stackTitle={stackTitle} />}
        </span>

        {sortButtons && (
          <span className="ml-auto">
            <SortButtons filters={filters} onChange={onChange} />
          </span>
        )}
      </div>

      {active && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {filters.contentLike && (
            <button
              type="button"
              onClick={() => onChange({ contentLike: null })}
              className="rounded-full bg-violet-800/70 px-2 py-0.5 text-violet-50 hover:bg-violet-700"
              title="Suche nach ähnlichem Inhalt beenden"
            >
              ◈ Inhalt wie {filters.contentLike.name} ✕
            </button>
          )}
          {filters.similarTo && (
            <>
              <button
                type="button"
                onClick={() => onChange({ similarTo: null })}
                className="rounded-full bg-emerald-800/70 px-2 py-0.5 text-emerald-50 hover:bg-emerald-700"
                title="Ähnlichkeitssuche beenden"
              >
                ≈ Ähnlich zu {filters.similarTo.name} ✕
              </button>
              <label className="flex items-center gap-1.5 text-neutral-400">
                Ähnlichkeit ab
                <input
                  type="range"
                  min={0.02}
                  max={0.5}
                  step={0.01}
                  // the slider shows similarity: right = stricter (smaller distance)
                  value={0.52 - filters.maxDistance}
                  onChange={(e) => onChange({ maxDistance: Number((0.52 - Number(e.target.value)).toFixed(2)) })}
                  aria-label="Mindest-Ähnlichkeit"
                  className="w-28 accent-emerald-500"
                />
                <span className="w-9 font-mono text-neutral-300">{Math.round((1 - filters.maxDistance) * 100)} %</span>
              </label>
            </>
          )}
          {filters.series && (
            <button
              type="button"
              onClick={() => onChange({ series: null })}
              className="rounded-full bg-teal-800/70 px-2 py-0.5 text-teal-50 hover:bg-teal-700"
              title="Nur die Bilder dieser Serie – Filter entfernen"
            >
              ▤ Serie: {filters.series.name} ✕
            </button>
          )}
          {filters.album && (
            <button
              type="button"
              onClick={() => onChange({ album: null })}
              className="rounded-full bg-fuchsia-800/70 px-2 py-0.5 text-fuchsia-50 hover:bg-fuchsia-700"
              title="Nur die Bilder dieses Albums – Filter entfernen"
            >
              ▦ Album: {filters.album.name} ✕
            </button>
          )}
          {filters.cluster && (
            <button
              type="button"
              onClick={() => onChange({ cluster: null })}
              className="rounded-full bg-indigo-800/70 px-2 py-0.5 text-indigo-50 hover:bg-indigo-700"
              title="Nur die Bilder dieses Themas – Filter entfernen"
            >
              ◍ Thema: {filters.cluster.name} ✕
            </button>
          )}
          {filters.variantGroup && (
            <button
              type="button"
              onClick={() => onChange({ variantGroup: null })}
              className="rounded-full bg-amber-800/60 px-2 py-0.5 text-amber-50 hover:bg-amber-700"
              title="Nur die Bilder dieser Variantengruppe – zurück zum Filter davor"
            >
              ≠ Variantengruppe {filters.variantGroup.id} ✕
            </button>
          )}
          {filters.paths.length > 0 && (
            <button
              type="button"
              onClick={() => onChange({ paths: [] })}
              className="rounded-full bg-amber-800/60 px-2 py-0.5 text-amber-50 hover:bg-amber-700"
              title={filters.paths.join("\n")}
            >
              Duplikatgruppe ({filters.paths.length}) ✕
            </button>
          )}
          {filters.promptHash && (
            <button
              type="button"
              onClick={() => onChange({ promptHash: null, promptLabel: null })}
              className="rounded-full bg-violet-800/60 px-2 py-0.5 text-violet-50 hover:bg-violet-700"
              title="Bilder mit genau diesem Prompt – Filter entfernen"
            >
              Prompt: {filters.promptLabel ?? "…"}… ✕
            </button>
          )}
          {filters.folder && (
            <button
              type="button"
              onClick={() => onChange({ folder: null })}
              className="rounded-full bg-neutral-800 px-2 py-0.5 text-neutral-200 hover:bg-neutral-700"
              title={filters.folder}
            >
              📁 {filters.folder.split("/").pop()} ✕
            </button>
          )}
          {chips.map((chip) => (
            <button
              key={chip.key}
              type="button"
              onClick={() => onChange(chip.clear)}
              className="rounded-full bg-neutral-800 px-2 py-0.5 text-neutral-200 hover:bg-neutral-700"
              title="Filter entfernen"
            >
              {chip.label} ✕
            </button>
          ))}
          {filters.untagged && (
            <button
              type="button"
              onClick={() => onChange({ untagged: false })}
              className="rounded-full bg-sky-700/60 px-2 py-0.5 text-sky-50 hover:bg-sky-600"
              title="Filter entfernen"
            >
              ohne Tags ✕
            </button>
          )}
          {filters.artists.map((path, i) => (
            <span key={`artist-${path}`} className="flex items-center gap-1.5">
              {i > 0 && <span className="text-neutral-500">ODER</span>}
              <button
                type="button"
                onClick={() => onChange({ artists: filters.artists.filter((a) => a !== path) })}
                className="rounded-full bg-violet-700/60 px-2 py-0.5 text-violet-50 hover:bg-violet-600"
                title="Artist mit Unter-Tags – entfernen"
                aria-label={`Artist ${artistName(path)} entfernen`}
              >
                🎨 {artistName(path)} ✕
              </button>
            </span>
          ))}
          {filters.artists.length > 0 && filters.works.length > 0 && <span className="text-neutral-500">UND</span>}
          {filters.works.map((path, i) => (
            <span key={`work-${path}`} className="flex items-center gap-1.5">
              {i > 0 && <span className="text-neutral-500">ODER</span>}
              <button
                type="button"
                onClick={() => onChange({ works: filters.works.filter((w) => w !== path) })}
                className="rounded-full bg-teal-700/60 px-2 py-0.5 text-teal-50 hover:bg-teal-600"
                title={`${path.replaceAll("|", " › ")} (mit Unter-Tags) – entfernen`}
                aria-label={`${workName(path)} entfernen`}
              >
                {path.includes("|") ? KIND_SIGN.character : KIND_SIGN.series} {workName(path)} ✕
              </button>
            </span>
          ))}
          {names.length > 0 && filters.tags.length > 0 && <span className="text-neutral-500">UND</span>}
          {filters.tags.map((tag, i) => (
            <span key={tag} className="flex items-center gap-1.5">
              {i > 0 && <span className="text-neutral-500">{filters.match === "all" ? "UND" : "ODER"}</span>}
              <button
                type="button"
                onClick={() => onChange({ tags: filters.tags.filter((t) => t !== tag) })}
                className="rounded-full bg-sky-700/60 px-2 py-0.5 text-sky-50 hover:bg-sky-600"
              >
                {tag.replaceAll("|", " › ")} ✕
              </button>
            </span>
          ))}
          {filters.excludeTags.map((tag) => (
            <button
              key={`not-${tag}`}
              type="button"
              onClick={() => onChange({ excludeTags: filters.excludeTags.filter((t) => t !== tag) })}
              className="rounded-full bg-red-900/60 px-2 py-0.5 text-red-50 hover:bg-red-800"
              title="Bilder mit diesem Tag werden ausgeblendet – Ausschluss entfernen"
            >
              ohne {tag.replaceAll("|", " › ")} ✕
            </button>
          ))}
          <button type="button" onClick={onReset} className="px-1 py-0.5 text-sky-400 hover:text-sky-300">
            zurücksetzen
          </button>
        </div>
      )}
    </div>
  );
}
