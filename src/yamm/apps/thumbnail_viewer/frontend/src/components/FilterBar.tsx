import { useEffect, useState, type ReactNode } from "react";
import {
  type Cameras,
  DEFAULT_FILTERS,
  type Filters,
  type MediaFilter,
  type MissingMode,
  type PromptPresence,
  type RatingOp,
  type SortOrder,
} from "../types";
import { cameraName, describeShotRange, SHOT_SETTINGS, type ShotSetting } from "../camera";
import { loadValue, save } from "../storage";
import { COLOR_LABELS } from "./labels";
import { Stars } from "./Stars";
import { useFeature } from "../catalog";

interface Props {
  filters: Filters;
  /** Cameras and lenses of the catalog (their selects are hidden without any). */
  cameras?: Cameras | null;
  onChange: (patch: Partial<Filters>) => void;
  onReset: () => void;
  /** The filter "Zurücksetzen" returns to (default: the catalog's start filter). */
  defaults?: Filters;
  /** Actions for everything the filter matches (duplicate check), before the sort order. */
  actions?: ReactNode;
  /** Tooltip of the series toggle (what stacking means here). */
  stackTitle?: string;
  /** Offer the search by content (the server can encode texts). */
  contentSearch?: boolean;
}

const ORDERS: { value: SortOrder; label: string }[] = [
  { value: "taken_desc", label: "Neueste zuerst" },
  { value: "taken", label: "Älteste zuerst" },
  { value: "rating", label: "Beste Bewertung" },
  { value: "name", label: "Ordner / Name" },
];

/** File name extensions offered by the extension filter: videos, PDF and PSD. */
const EXTENSIONS = ["avi", "flv", "m4v", "mkv", "mov", "mp4", "mpeg", "mpg", "pdf", "psd", "webm", "wmv"];

const MISSING: { value: MissingMode; label: string }[] = [
  { value: "hide", label: "fehlende ausblenden" },
  { value: "show", label: "fehlende zeigen" },
  { value: "only", label: "nur fehlende" },
];

const PRESENCE: { value: PromptPresence; label: string }[] = [
  { value: "any", label: "mit & ohne Prompt" },
  { value: "yes", label: "nur mit Prompt" },
  { value: "no", label: "nur ohne Prompt" },
];
const SUGGESTION_PRESENCE: { value: PromptPresence; label: string }[] = [
  { value: "any", label: "mit & ohne ⇄ Alternative" },
  { value: "yes", label: "nur mit ⇄ alternativem Prompt" },
  { value: "no", label: "nur ohne ⇄ alternativen Prompt" },
];

const SEARCH_DELAY_MS = 400;

const RATING_OPS: { value: RatingOp; label: string; title: string }[] = [
  { value: "ge", label: "ab", title: "mindestens so viele Sterne" },
  { value: "eq", label: "genau", title: "genau so viele Sterne (0 = unbewertet)" },
  { value: "le", label: "bis", title: "höchstens so viele Sterne" },
];

type RejectMode = "hide" | "show" | "only";

const REJECT_MODES: { value: RejectMode; label: string }[] = [
  { value: "hide", label: "abgelehnte ausblenden" },
  { value: "show", label: "abgelehnte zeigen" },
  { value: "only", label: "nur abgelehnte" },
];

const rejectMode = (f: Filters): RejectMode => (f.rejectedOnly ? "only" : f.rejected ? "show" : "hide");

interface SearchProps {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label: string;
  title?: string;
  className?: string;
}

/** Text filter that follows the input with a delay (every change reloads the images). */
function SearchInput({ value, onChange, placeholder, label, title, className = "w-44" }: SearchProps) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  useEffect(() => {
    if (text === value) return;
    const timer = setTimeout(() => onChange(text), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [text, value, onChange]);
  return (
    <input
      value={text}
      onChange={(e) => setText(e.target.value)}
      placeholder={placeholder}
      aria-label={label}
      title={title}
      className={`${className} rounded-md border bg-neutral-950 px-2 py-1 text-xs outline-none focus:border-sky-500 ${text.trim() ? "border-sky-600" : "border-neutral-700"}`}
    />
  );
}

const MORE_KEY = "yamm.thumbnails.moreFilters";

/** `YYYY-MM-DD` as a German date. */
const germanDate = (value: string) => value.split("-").reverse().join(".");

interface Chip {
  key: string;
  label: string;
  title?: string;
  clear: Partial<Filters>;
}

/** The filters behind "Filter ▾" that differ from the default, as removable chips. */
function moreChips(filters: Filters): Chip[] {
  const chips: Chip[] = [];
  const reject = rejectMode(filters);
  if (reject !== "hide") {
    chips.push({
      key: "rejected",
      label: REJECT_MODES.find((m) => m.value === reject)!.label,
      clear: { rejected: false, rejectedOnly: false },
    });
  }
  if (filters.missing !== "hide") {
    chips.push({
      key: "missing",
      label: MISSING.find((m) => m.value === filters.missing)!.label,
      clear: { missing: "hide" },
    });
  }
  if (filters.media !== "all") {
    chips.push({
      key: "media",
      label: { image: "nur Bilder", video: "▶ nur Videos", pdf: "nur PDFs", raw: "nur RAW", convert: "Videos zum Umwandeln" }[filters.media],
      clear: { media: "all" },
    });
  }
  if (filters.extension) {
    chips.push({ key: "extension", label: `.${filters.extension}`, clear: { extension: "" } });
  }
  if (filters.damaged) chips.push({ key: "damaged", label: "⚠ nur beschädigte", clear: { damaged: false } });
  if (filters.takenFrom || filters.takenTo) {
    const from = filters.takenFrom ? germanDate(filters.takenFrom) : "…";
    const to = filters.takenTo ? germanDate(filters.takenTo) : "…";
    chips.push({ key: "date", label: `📅 ${from} – ${to}`, clear: { takenFrom: "", takenTo: "" } });
  }
  if (filters.camera) chips.push({ key: "camera", label: `📷 ${filters.camera}`, clear: { camera: null } });
  if (filters.lens) chips.push({ key: "lens", label: `◎ ${filters.lens}`, clear: { lens: null } });
  for (const setting of SHOT_SETTINGS) {
    const range = describeShotRange(setting, filters);
    if (range) {
      chips.push({ key: setting.key, label: `${setting.label} ${range}`, clear: { [setting.from]: null, [setting.to]: null } });
    }
  }
  if (filters.prompt.trim()) {
    chips.push({ key: "prompt", label: `Prompt enthält „${filters.prompt.trim()}“`, clear: { prompt: "" } });
  }
  if (filters.hasPrompt !== "any") {
    chips.push({
      key: "hasPrompt",
      label: PRESENCE.find((m) => m.value === filters.hasPrompt)!.label,
      clear: { hasPrompt: "any" },
    });
  }
  if (filters.hasSuggestion !== "any") {
    chips.push({
      key: "hasSuggestion",
      label: SUGGESTION_PRESENCE.find((m) => m.value === filters.hasSuggestion)!.label,
      clear: { hasSuggestion: "any" },
    });
  }
  return chips;
}

const selectClass = (changed: boolean, extra = "") =>
  `rounded-md border bg-neutral-950 px-2 py-1 text-xs ${changed ? "border-sky-600" : "border-neutral-700"} ${extra}`;

/** A bound of a shot range: typed freely, applied on Enter or when leaving the field. */
function BoundInput({
  value,
  setting,
  placeholder,
  label,
  onChange,
}: {
  value: number | null;
  setting: ShotSetting;
  placeholder: string;
  label: string;
  onChange: (value: number | null) => void;
}) {
  const shown = value === null ? "" : setting.key === "exposure" ? setting.format(value).replace(" s", "") : String(value);
  const [text, setText] = useState(shown);
  useEffect(() => setText(shown), [shown]);

  function apply() {
    const parsed = setting.parse(text);
    if (!text.trim()) {
      if (value !== null) onChange(null);
    } else if (parsed === null) {
      setText(shown); // not readable: keep the old bound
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
      inputMode={setting.key === "exposure" ? "text" : "decimal"}
      className={`w-16 rounded-md border bg-neutral-950 px-1.5 py-0.5 text-xs ${value !== null ? "border-sky-600" : "border-neutral-700"}`}
    />
  );
}

const SHOT_KEY = "yamm.thumbnails.shotFilters";

/**
 * The foldable group "Aufnahme": camera, lens and the shot ranges (focal length, f-number,
 * ISO, exposure). Hidden while the catalog knows none of them.
 */
function ShotGroup({
  filters,
  cameras,
  onChange,
}: {
  filters: Filters;
  cameras: Cameras;
  onChange: (patch: Partial<Filters>) => void;
}) {
  const [open, setOpen] = useState(() => loadValue(SHOT_KEY, false));
  const settings = SHOT_SETTINGS.filter((s) => cameras.ranges?.[s.key] || filters[s.from] !== null || filters[s.to] !== null);
  if (!cameras.cameras.length && !cameras.lenses.length && !settings.length) return null;
  const set =
    filters.camera !== null || filters.lens !== null || SHOT_SETTINGS.some((s) => filters[s.from] !== null || filters[s.to] !== null);

  function toggle() {
    setOpen(!open);
    save(SHOT_KEY, !open);
  }

  return (
    <div role="group" aria-label="Aufnahme" className="flex w-full flex-wrap items-center gap-x-3 gap-y-1.5">
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        className={`flex items-center gap-1 text-xs ${set ? "text-sky-200" : "text-neutral-400"} hover:text-neutral-200`}
        title="Filter nach Kamera, Objektiv, Brennweite, Blende, ISO und Belichtungszeit"
      >
        <span aria-hidden="true" className="inline-block w-2.5 text-[0.6rem]">{open ? "▼" : "▶"}</span>
        📷 Aufnahme
      </button>
      {open && (
        <>
          {cameras.cameras.length > 0 && (
            <select
              value={filters.camera ?? ""}
              onChange={(e) => onChange({ camera: e.target.value || null })}
              aria-label="Kamera"
              className={selectClass(filters.camera !== null, "max-w-44")}
            >
              <option value="">alle Kameras</option>
              {cameras.cameras.map((c) => (
                <option key={c.name} value={c.name}>
                  {cameraName({ camera_maker: c.maker, camera_model: c.name })} ({c.images})
                </option>
              ))}
            </select>
          )}
          {cameras.lenses.length > 0 && (
            <select
              value={filters.lens ?? ""}
              onChange={(e) => onChange({ lens: e.target.value || null })}
              aria-label="Objektiv"
              className={selectClass(filters.lens !== null, "max-w-44")}
            >
              <option value="">alle Objektive</option>
              {cameras.lenses.map((l) => (
                <option key={l.name} value={l.name}>
                  {l.name} ({l.images})
                </option>
              ))}
            </select>
          )}
          {settings.map((setting) => {
            const range = cameras.ranges?.[setting.key];
            const hint = (v: number | undefined) =>
              v === undefined ? "" : setting.key === "exposure" ? setting.format(v).replace(" s", "") : String(Number(v.toFixed(1)));
            return (
              <span key={setting.key} className="flex items-center gap-1 text-xs text-neutral-400" role="group" aria-label={setting.label}>
                {setting.label}
                <BoundInput
                  value={filters[setting.from]}
                  setting={setting}
                  placeholder={hint(range?.min)}
                  label={`${setting.label} von`}
                  onChange={(value) => onChange({ [setting.from]: value })}
                />
                –
                <BoundInput
                  value={filters[setting.to]}
                  setting={setting}
                  placeholder={hint(range?.max)}
                  label={`${setting.label} bis`}
                  onChange={(value) => onChange({ [setting.to]: value })}
                />
              </span>
            );
          })}
        </>
      )}
    </div>
  );
}

const STACK_TITLE = "An: eine Serie (Serienbilder, KI-Batch) als Stapel mit ihrem Titelbild zeigen · Aus: alle Bilder einzeln";

export function FilterBar({
  filters,
  onChange,
  onReset,
  defaults = DEFAULT_FILTERS,
  cameras = null,
  actions,
  stackTitle = STACK_TITLE,
  contentSearch = false,
}: Props) {
  const [more, setMore] = useState(() => loadValue(MORE_KEY, false));
  // hidden by the catalog type; chips of a saved filter stay so they can be removed
  const prompts = useFeature("prompts");
  const exifFilters = useFeature("exif_filters");
  const raw = useFeature("raw");
  const chips = moreChips(filters);
  const active =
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
    chips.length > 0;

  function toggleMore() {
    setMore(!more);
    save(MORE_KEY, !more);
  }

  const showChips =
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

        <button
          type="button"
          onClick={toggleMore}
          aria-expanded={more}
          className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs ${more || chips.length ? "border-sky-600 text-sky-100" : "border-neutral-700 text-neutral-300"} hover:bg-neutral-800`}
          title="Abgelehnte, fehlende, beschädigte, Datum, Aufnahme (Kamera, Objektiv, Brennweite, Blende, ISO, Belichtung) und Prompt"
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
          {actions}
          <button
            type="button"
            aria-pressed={filters.stackSeries}
            disabled={filters.series !== null}
            onClick={() => onChange({ stackSeries: !filters.stackSeries })}
            title={filters.series ? "Eine Serie zeigt immer alle ihre Bilder" : stackTitle}
            className={`rounded-md border px-2 py-1 text-xs disabled:opacity-50 ${filters.stackSeries ? "border-neutral-700 text-neutral-200" : "border-sky-600 text-sky-100"} hover:bg-neutral-800`}
          >
            ▤ {filters.stackSeries ? "Serien gestapelt" : "Serien einzeln"}
          </button>
          <select
            value={filters.order}
            onChange={(e) => onChange({ order: e.target.value as SortOrder })}
            disabled={filters.content.trim() !== "" || filters.contentLike !== null}
            title={
              filters.content.trim() || filters.contentLike ? "Die Inhaltssuche zeigt die passendsten Bilder zuerst" : undefined
            }
            className="rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs disabled:opacity-50"
            aria-label="Sortierung"
          >
            {ORDERS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </span>
      </div>

      {more && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-neutral-800 bg-neutral-900/60 p-2 text-sm">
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

          {exifFilters && cameras && <ShotGroup filters={filters} cameras={cameras} onChange={onChange} />}

          {prompts && <>
          <SearchInput
            value={filters.prompt}
            onChange={(prompt) => onChange({ prompt })}
            placeholder="Prompt enthält …"
            label="Prompt enthält"
            title='Volltextsuche in den Prompts: Wörter, "Phrase", or, -ausschließen; ein Tag-Name oder Synonym findet auch die anderen Wörter des Tags (Terrasse → veranda)'
          />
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
          </>}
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
