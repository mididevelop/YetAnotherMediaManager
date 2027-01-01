import { cameraName, SHOT_SETTINGS } from "../../camera";
import type { Cameras, Filters } from "../../types";
import { BoundInput } from "./BoundInput";
import { FilterMenu, MenuRow, Range } from "./FilterMenu";
import { selectClass } from "./options.ts";

/**
 * "Aufnahme ▾": camera, lens and the shot ranges (focal length, f-number, ISO, exposure).
 * Hidden while the catalog knows none of them.
 */
export function ShotMenu({
  filters,
  cameras,
  count,
  onChange,
}: {
  filters: Filters;
  cameras: Cameras;
  count: number;
  onChange: (patch: Partial<Filters>) => void;
}) {
  const settings = SHOT_SETTINGS.filter((s) => cameras.ranges?.[s.key] || filters[s.from] !== null || filters[s.to] !== null);
  if (!cameras.cameras.length && !cameras.lenses.length && !settings.length) return null;

  return (
    <FilterMenu label="Aufnahme" count={count} title="Kamera, Objektiv, Brennweite, Blende, ISO und Belichtungszeit">
      {cameras.cameras.length > 0 && (
        <MenuRow label="Kamera">
          <select
            value={filters.camera ?? ""}
            onChange={(e) => onChange({ camera: e.target.value || null })}
            aria-label="Kamera"
            className={selectClass(filters.camera !== null)}
          >
            <option value="">alle Kameras</option>
            {cameras.cameras.map((c) => (
              <option key={c.name} value={c.name}>
                {cameraName({ camera_maker: c.maker, camera_model: c.name })} ({c.images})
              </option>
            ))}
          </select>
        </MenuRow>
      )}
      {cameras.lenses.length > 0 && (
        <MenuRow label="Objektiv">
          <select
            value={filters.lens ?? ""}
            onChange={(e) => onChange({ lens: e.target.value || null })}
            aria-label="Objektiv"
            className={selectClass(filters.lens !== null)}
          >
            <option value="">alle Objektive</option>
            {cameras.lenses.map((l) => (
              <option key={l.name} value={l.name}>
                {l.name} ({l.images})
              </option>
            ))}
          </select>
        </MenuRow>
      )}
      {settings.map((setting) => {
        const range = cameras.ranges?.[setting.key];
        const hint = (v: number | undefined) =>
          v === undefined ? "" : setting.key === "exposure" ? setting.format(v).replace(" s", "") : String(Number(v.toFixed(1)));
        const shown = (v: number | null) =>
          v === null ? "" : setting.key === "exposure" ? setting.format(v).replace(" s", "") : String(v);
        return (
          <MenuRow key={setting.key} label={setting.label}>
            <Range label={setting.label}>
              <BoundInput
                value={filters[setting.from]}
                shown={shown(filters[setting.from])}
                parse={setting.parse}
                text={setting.key === "exposure"}
                placeholder={hint(range?.min)}
                label={`${setting.label} von`}
                onChange={(value) => onChange({ [setting.from]: value })}
              />
              <BoundInput
                value={filters[setting.to]}
                shown={shown(filters[setting.to])}
                parse={setting.parse}
                text={setting.key === "exposure"}
                placeholder={hint(range?.max)}
                label={`${setting.label} bis`}
                onChange={(value) => onChange({ [setting.to]: value })}
              />
            </Range>
          </MenuRow>
        );
      })}
    </FilterMenu>
  );
}
