import { useFeature } from "../../catalog";
import { formatSize, parseSize } from "../../fileSize";
import type { Filters, MediaFilter } from "../../types";
import { BoundInput } from "./BoundInput";
import { FilterMenu, MenuRow, Range, Segments } from "./FilterMenu";
import { EXTENSIONS, MISSING, REJECT_MODES, rejectMode, selectClass } from "./options.ts";
import { VariantsRow } from "./VariantsRow";

const dateClass = (set: boolean) =>
  `w-full min-w-0 rounded-md border bg-neutral-950 px-1.5 py-0.5 text-xs text-neutral-200 [color-scheme:dark] ${set ? "border-sky-600" : "border-neutral-700"}`;

/** "Datei ▾": kind and extension, damaged, missing and rejected files, size and date. */
export function FileMenu({
  filters,
  count,
  variants,
  onChange,
}: {
  filters: Filters;
  count: number;
  /** Also the variants (catalogs without the menu "Prompt"). */
  variants: boolean;
  onChange: (patch: Partial<Filters>) => void;
}) {
  const raw = useFeature("raw");
  return (
    <FilterMenu
      label="Datei"
      count={count}
      title="Dateiart, Endung, beschädigte, fehlende und abgelehnte Dateien, Größe und Datum"
    >
      <MenuRow label="Art">
        <select
          value={filters.media}
          onChange={(e) => onChange({ media: e.target.value as MediaFilter })}
          className={selectClass(filters.media !== "all")}
          aria-label="Art der Dateien"
        >
          <option value="all">alle Dateiarten</option>
          <option value="image">nur Bilder</option>
          <option value="video">nur Videos</option>
          <option value="convert" title="Videos, die der Browser erst nach einer Umwandlung abspielt">
            Videos zum Umwandeln
          </option>
          <option value="pdf">nur PDFs</option>
          {(raw || filters.media === "raw") && <option value="raw">nur RAW</option>}
        </select>
      </MenuRow>
      <MenuRow label="Endung" title="Nur Dateien mit dieser Endung, z. B. Videos als mkv">
        <select
          value={filters.extension}
          onChange={(e) => onChange({ extension: e.target.value })}
          className={selectClass(filters.extension !== "")}
          aria-label="Dateiendung"
        >
          <option value="">alle Endungen</option>
          {EXTENSIONS.map((ext) => (
            <option key={ext} value={ext}>
              .{ext}
            </option>
          ))}
        </select>
      </MenuRow>
      <MenuRow
        label="Zustand"
        title="Abgeschnittene oder nicht lesbare Dateien (von der Prüfung oder beim Laden der Vorschau erkannt)"
      >
        <Segments
          label="Beschädigte Dateien"
          value={filters.damaged ? "only" : "all"}
          base="all"
          options={[
            { value: "all", short: "alle" },
            { value: "only", short: "nur beschädigte" },
          ]}
          onChange={(v) => onChange({ damaged: v === "only" })}
        />
      </MenuRow>
      <MenuRow label="Fehlende" title="Bilder, deren Datei bei der letzten Prüfung nicht gefunden wurde">
        <Segments
          label="Fehlende Dateien"
          value={filters.missing}
          base="hide"
          options={MISSING}
          onChange={(missing) => onChange({ missing })}
        />
      </MenuRow>
      <MenuRow label="Abgelehnte">
        <Segments
          label="Abgelehnte Bilder"
          value={rejectMode(filters)}
          base="hide"
          options={REJECT_MODES}
          onChange={(mode) => onChange({ rejected: mode !== "hide", rejectedOnly: mode === "only" })}
        />
      </MenuRow>
      {variants && <VariantsRow filters={filters} onChange={onChange} />}
      <MenuRow label="Größe" title="Größe der Datei in MB; auch mit Einheit, z. B. 500 KB oder 1,5 GB">
        <Range label="Dateigröße">
          <BoundInput
            value={filters.sizeFrom}
            shown={filters.sizeFrom === null ? "" : formatSize(filters.sizeFrom)}
            parse={parseSize}
            text
            placeholder="ab MB"
            label="Dateigröße von"
            onChange={(sizeFrom) => onChange({ sizeFrom })}
          />
          <BoundInput
            value={filters.sizeTo}
            shown={filters.sizeTo === null ? "" : formatSize(filters.sizeTo)}
            parse={parseSize}
            text
            placeholder="bis MB"
            label="Dateigröße bis"
            onChange={(sizeTo) => onChange({ sizeTo })}
          />
        </Range>
      </MenuRow>
      <MenuRow label="Datum">
        <Range label="Datum">
          <input
            type="date"
            value={filters.takenFrom}
            max={filters.takenTo || undefined}
            onChange={(e) => onChange({ takenFrom: e.target.value })}
            aria-label="Datum von"
            className={dateClass(filters.takenFrom !== "")}
          />
          <input
            type="date"
            value={filters.takenTo}
            min={filters.takenFrom || undefined}
            onChange={(e) => onChange({ takenTo: e.target.value })}
            aria-label="Datum bis"
            className={dateClass(filters.takenTo !== "")}
          />
        </Range>
      </MenuRow>
    </FilterMenu>
  );
}
