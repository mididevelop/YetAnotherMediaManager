import { useState } from "react";
import { useFeature } from "../catalog";
import {
  type Artist,
  type Cameras,
  DEFAULT_FILTERS,
  type Filters,
  type MediaFilter,
  type MissingMode,
  type PromptPresence,
  type RatingOp,
} from "../types";
import { formatSize, parseSize } from "../fileSize";
import { artistName, workName } from "../filters";
import { loadValue, save } from "../storage";
import { moreChips } from "./filterBar/chips.ts";
import {
  EXTENSIONS,
  MISSING,
  PRESENCE,
  RATING_OPS,
  REJECT_MODES,
  rejectMode,
  type RejectMode,
  selectClass,
  SUGGESTION_PRESENCE,
} from "./filterBar/options.ts";
import { BoundInput } from "./filterBar/BoundInput";
import { KIND_SIGN, NameInput } from "./filterBar/NameInput";
import { SearchInput } from "./filterBar/SearchInput";
import { SortButtons } from "./filterBar/SortButtons";
import { ViewControls } from "./filterBar/ViewControls";
import { GeneratorGroup } from "./filterBar/GeneratorGroup";
import { ShotGroup } from "./filterBar/ShotGroup";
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

const MORE_KEY = "yamm.thumbnails.moreFilters";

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
  const [more, setMore] = useState(() => loadValue(MORE_KEY, false));
  // hidden by the catalog type; chips of a saved filter stay so they can be removed
  const prompts = useFeature("prompts");
  // converted prompts come from the image model
  const captioner = useFeature("captioner");
  const exifFilters = useFeature("exif_filters");
  const raw = useFeature("raw");
  const nameTags = useFeature("name_tags");
  const chips = moreChips(filters);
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

  function toggleMore() {
    setMore(!more);
    save(MORE_KEY, !more);
  }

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

  const showChips =
    filters.artists.length > 0 ||
    filters.works.length > 0 ||
    filters.tags.length > 0 ||
    filters.excludeTags.length > 0 ||
    filters.untagged ||
    filters.folder ||
    filters.promptHash ||
    filters.paths.length > 0 ||
    filters.similarTo ||
    filters.contentLike ||
    filters.series ||
    filters.cluster ||
    filters.album ||
    filters.variantGroup ||
    (!more && chips.length > 0);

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

        <SearchInput
          value={filters.filename}
          onChange={(filename) => onChange({ filename })}
          placeholder="Name oder Text enthält …"
          label="Name oder Text enthält"
          title="Dateiname, Titel, Beschreibung, Urheber, Herausgeber, Rechte oder Notizen"
          className="w-full sm:w-44"
        />

        {(contentSearch || filters.content.trim() !== "") && (
          <SearchInput
            value={filters.content}
            onChange={(content) => onChange({ content, contentLike: null })}
            placeholder="Bildinhalt, z. B. Hund am Strand"
            label="Bildinhalt"
            title="Inhaltssuche: findet Bilder nach einer Beschreibung ihres Inhalts (auch auf Englisch), passendste zuerst; die übrigen Filter gelten weiter"
            className="w-full sm:w-56"
          />
        )}

        {nameTags && (
          <NameInput
            chosen={names}
            onAdd={addName}
            onRemoveLast={() =>
              onChange(filters.works.length > 0 ? { works: filters.works.slice(0, -1) } : { artists: filters.artists.slice(0, -1) })
            }
          />
        )}

        <button
          type="button"
          onClick={toggleMore}
          aria-expanded={more}
          className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs ${more || chips.length ? "border-sky-600 text-sky-100" : "border-neutral-700 text-neutral-300"} hover:bg-neutral-800`}
          title="Prompt, Dateiart, Abgelehnte, Endung, Dateigröße, fehlende, beschädigte, Varianten, Datum und Aufnahme (Kamera, Objektiv, Brennweite, Blende, ISO, Belichtung)"
        >
          Filter
          {chips.length > 0 && (
            <span className="rounded-full bg-sky-600 px-1.5 text-[10px] leading-4 text-white">{chips.length}</span>
          )}
          <span aria-hidden="true">{more ? "▴" : "▾"}</span>
        </button>

        <span className="flex flex-wrap items-center gap-2 sm:gap-3">
          {active && (
            <button type="button" onClick={onReset} className="text-xs text-sky-400 hover:text-sky-300">
              zurücksetzen
            </button>
          )}
          {viewControls && <ViewControls filters={filters} onChange={onChange} stackTitle={stackTitle} />}
        </span>

        {sortButtons && (
          <span className="ml-auto">
            <SortButtons filters={filters} onChange={onChange} />
          </span>
        )}
      </div>

      {more && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-neutral-800 bg-neutral-900/60 p-2 text-sm">
          {prompts && (
            <SearchInput
              value={filters.prompt}
              onChange={(prompt) => onChange({ prompt })}
              placeholder="Prompt enthält …"
              label="Prompt enthält"
              title='Volltextsuche in den Prompts: Wörter, "Phrase", or, -ausschließen; ein Tag-Name oder Synonym findet auch die anderen Wörter des Tags (Terrasse → veranda)'
            />
          )}

          <select
            value={filters.media}
            onChange={(e) => onChange({ media: e.target.value as MediaFilter })}
            className={`rounded-md border bg-neutral-950 px-2 py-1 text-xs ${filters.media !== "all" ? "border-violet-600 text-violet-200" : "border-neutral-700"}`}
            aria-label="Art der Dateien"
            title={`Alle Dateien oder nur Bilder, Videos${raw ? ", PDFs oder Kamera-RAW-Dateien" : " oder PDFs"}`}
          >
            <option value="all">Alle Dateiarten</option>
            <option value="image">nur Bilder</option>
            <option value="video">nur Videos</option>
            <option value="convert" title="Videos, die der Browser erst nach einer Umwandlung abspielt">
              Videos zum Umwandeln
            </option>
            <option value="pdf">nur PDFs</option>
            {(raw || filters.media === "raw") && <option value="raw">nur RAW</option>}
          </select>

          <select
            value={rejectMode(filters)}
            onChange={(e) => {
              const mode = e.target.value as RejectMode;
              onChange({ rejected: mode !== "hide", rejectedOnly: mode === "only" });
            }}
            aria-label="Abgelehnte Bilder"
            className={selectClass(rejectMode(filters) !== "hide")}
          >
            {REJECT_MODES.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>

          <select
            value={filters.extension}
            onChange={(e) => onChange({ extension: e.target.value })}
            className={`rounded-md border bg-neutral-950 px-2 py-1 text-xs ${filters.extension ? "border-violet-600 text-violet-200" : "border-neutral-700"}`}
            aria-label="Dateiendung"
            title="Nur Dateien mit dieser Endung, z. B. Videos als mkv"
          >
            <option value="">Alle Endungen</option>
            {EXTENSIONS.map((ext) => (
              <option key={ext} value={ext}>
                .{ext}
              </option>
            ))}
          </select>

          {prompts && (
            <select
              value={filters.hasPrompt}
              onChange={(e) => onChange({ hasPrompt: e.target.value as PromptPresence })}
              className={selectClass(filters.hasPrompt !== "any")}
              aria-label="Prompt vorhanden"
            >
              {PRESENCE.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          )}

          {prompts && captioner && (
            <select
              value={filters.hasSuggestion}
              onChange={(e) => onChange({ hasSuggestion: e.target.value as PromptPresence })}
              className={selectClass(filters.hasSuggestion !== "any")}
              aria-label="Umgewandelte Prompts (⇄)"
              title="Alternativer Prompt: für SDXL, Midjourney oder Flux umgewandelt (⇄ auf der Kachel)"
            >
              {SUGGESTION_PRESENCE.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          )}

          <select
            value={filters.missing}
            onChange={(e) => onChange({ missing: e.target.value as MissingMode })}
            className={`rounded-md border bg-neutral-950 px-2 py-1 text-xs ${filters.missing === "hide" ? "border-neutral-700" : "border-red-700 text-red-200"}`}
            aria-label="Fehlende Dateien"
            title="Bilder, deren Datei bei der letzten Prüfung nicht gefunden wurde"
          >
            {MISSING.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>

          <select
            value={filters.damaged ? "only" : "all"}
            onChange={(e) => onChange({ damaged: e.target.value === "only" })}
            className={`rounded-md border bg-neutral-950 px-2 py-1 text-xs ${filters.damaged ? "border-amber-600 text-amber-200" : "border-neutral-700"}`}
            aria-label="Beschädigte Dateien"
            title="Abgeschnittene oder nicht lesbare Dateien (von der Prüfung oder beim Laden der Vorschau erkannt)"
          >
            <option value="all">alle Dateien</option>
            <option value="only">nur beschädigte</option>
          </select>

          <select
            value={filters.variants ? "only" : "all"}
            onChange={(e) => onChange({ variants: e.target.value === "only" })}
            className={`rounded-md border bg-neutral-950 px-2 py-1 text-xs ${filters.variants ? "border-amber-600 text-amber-200" : "border-neutral-700"}`}
            aria-label="Varianten"
            title="Bilder einer Variantengruppe (≠) oder aus einem Varianten-Ordner: der Duplikat-Scan meldet sie nicht untereinander"
          >
            <option value="all">mit und ohne Varianten</option>
            <option value="only">nur Varianten</option>
          </select>

          <span className="flex items-center gap-1 text-xs text-neutral-400" role="group" aria-label="Datum">
            <input
              type="date"
              value={filters.takenFrom}
              max={filters.takenTo || undefined}
              onChange={(e) => onChange({ takenFrom: e.target.value })}
              aria-label="Datum von"
              className={`rounded-md border bg-neutral-950 px-1.5 py-0.5 text-xs [color-scheme:dark] ${filters.takenFrom ? "border-sky-600" : "border-neutral-700"}`}
            />
            –
            <input
              type="date"
              value={filters.takenTo}
              min={filters.takenFrom || undefined}
              onChange={(e) => onChange({ takenTo: e.target.value })}
              aria-label="Datum bis"
              className={`rounded-md border bg-neutral-950 px-1.5 py-0.5 text-xs [color-scheme:dark] ${filters.takenTo ? "border-sky-600" : "border-neutral-700"}`}
            />
          </span>

          <span
            className="flex items-center gap-1 text-xs text-neutral-400"
            role="group"
            aria-label="Dateigröße"
            title="Größe der Datei in MB; auch mit Einheit, z. B. 500 KB oder 1,5 GB"
          >
            Größe
            <BoundInput
              value={filters.sizeFrom}
              shown={filters.sizeFrom === null ? "" : formatSize(filters.sizeFrom)}
              parse={parseSize}
              text
              placeholder="ab MB"
              label="Dateigröße von"
              onChange={(sizeFrom) => onChange({ sizeFrom })}
            />
            –
            <BoundInput
              value={filters.sizeTo}
              shown={filters.sizeTo === null ? "" : formatSize(filters.sizeTo)}
              parse={parseSize}
              text
              placeholder="bis MB"
              label="Dateigröße bis"
              onChange={(sizeTo) => onChange({ sizeTo })}
            />
          </span>

          {prompts && <GeneratorGroup filters={filters} onChange={onChange} />}
          {exifFilters && cameras && <ShotGroup filters={filters} cameras={cameras} onChange={onChange} />}
        </div>
      )}

      {showChips && (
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
          {!more &&
            chips.map((chip) => (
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
        </div>
      )}
    </div>
  );
}
