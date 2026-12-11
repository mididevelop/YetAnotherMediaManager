import { useEffect, useState } from "react";
import { cameraName, SHOT_SETTINGS, type ShotSetting } from "../../camera";
import { loadValue, save } from "../../storage";
import type { Cameras, Filters } from "../../types";
import { selectClass } from "./options.ts";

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
export function ShotGroup({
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
