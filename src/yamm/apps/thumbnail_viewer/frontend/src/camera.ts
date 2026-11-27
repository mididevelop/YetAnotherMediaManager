import type { CameraFields, Cameras, Filters } from "./types";

/** Exposure time as photographers write it: `1/250 s`, `2 s`. */
export function formatExposure(seconds: number): string {
  if (seconds >= 1) return `${Number(seconds.toFixed(1))} s`;
  return `1/${Math.round(1 / seconds)} s`;
}

/** Read an exposure time typed as `1/250`, `0.5` or `2` (seconds); `null`: not a time. */
export function parseExposure(text: string): number | null {
  const value = text.trim().replace(/\s*s$/, "").replace(",", ".");
  const fraction = /^(\d+(?:\.\d+)?)\s*\/\s*(\d+(?:\.\d+)?)$/.exec(value);
  const seconds = fraction ? Number(fraction[1]) / Number(fraction[2]) : value ? Number(value) : Number.NaN;
  return Number.isFinite(seconds) && seconds > 0 ? seconds : null;
}

/** A shot setting with a range filter ("Aufnahme" group of the filter bar). */
export interface ShotSetting {
  key: keyof Cameras["ranges"];
  label: string;
  from: "focalFrom" | "apertureFrom" | "isoFrom" | "exposureFrom";
  to: "focalTo" | "apertureTo" | "isoTo" | "exposureTo";
  /** The value as photographers write it. */
  format: (value: number) => string;
  /** Read a typed value (`null`: none or not readable). */
  parse: (text: string) => number | null;
  /** Shown in the input while it is empty, from the catalog's range. */
  hint?: string;
}

const decimal = (text: string): number | null => {
  const value = Number(text.trim().replace(",", "."));
  return text.trim() && Number.isFinite(value) && value >= 0 ? value : null;
};

export const SHOT_SETTINGS: readonly ShotSetting[] = [
  { key: "focal", label: "Brennweite", from: "focalFrom", to: "focalTo", format: (v) => `${Number(v.toFixed(1))} mm`, parse: decimal },
  { key: "aperture", label: "Blende", from: "apertureFrom", to: "apertureTo", format: (v) => `f/${Number(v.toFixed(1))}`, parse: (t) => decimal(t.replace(/^f\s*\//i, "")) },
  { key: "iso", label: "ISO", from: "isoFrom", to: "isoTo", format: (v) => `ISO ${Math.round(v)}`, parse: (t) => { const v = decimal(t); return v === null ? null : Math.round(v); } },
  { key: "exposure", label: "Belichtung", from: "exposureFrom", to: "exposureTo", format: formatExposure, parse: parseExposure },
];

/** One shot range as text, e.g. "24 mm – 70 mm", "≥ ISO 800" (`null`: not set). */
export function describeShotRange(setting: ShotSetting, filters: Pick<Filters, ShotSetting["from"] | ShotSetting["to"]>): string | null {
  const low = filters[setting.from];
  const high = filters[setting.to];
  if (low === null && high === null) return null;
  if (low !== null && high !== null) return `${setting.format(low)} – ${setting.format(high)}`;
  return low !== null ? `≥ ${setting.format(low)}` : `≤ ${setting.format(high!)}`;
}

/** Camera name without a repeated maker ("Canon Canon EOS R5" → "Canon EOS R5"). */
export function cameraName(camera: Pick<CameraFields, "camera_maker" | "camera_model">): string {
  const { camera_maker: maker, camera_model: model } = camera;
  if (!model) return maker ?? "";
  return maker && !model.toLowerCase().startsWith(maker.toLowerCase()) ? `${maker} ${model}` : model;
}

/** One line with camera, lens and exposure, e.g. "SONY ILCE-5000 · 1/250 s · f/6.3 · ISO 100". */
export function cameraLine(camera: CameraFields): string {
  const parts = [
    cameraName(camera),
    camera.lens,
    camera.exposure_time ? formatExposure(camera.exposure_time) : null,
    camera.aperture ? `f/${Number(camera.aperture.toFixed(1))}` : null,
    camera.iso ? `ISO ${camera.iso}` : null,
    camera.focal_length ? `${Number(camera.focal_length.toFixed(1))} mm` : null,
  ];
  return parts.filter(Boolean).join(" · ");
}
