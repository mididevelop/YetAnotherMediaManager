import type { CameraFields } from "./types";

/** Exposure time as photographers write it: `1/250 s`, `2 s`. */
export function formatExposure(seconds: number): string {
  if (seconds >= 1) return `${Number(seconds.toFixed(1))} s`;
  return `1/${Math.round(1 / seconds)} s`;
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
