/** Portrait, landscape or square from an image's size, free of React and the DOM. */

export type Orientation = "portrait" | "landscape" | "square";

export const ORIENTATION_LABELS: Record<Orientation, string> = {
  portrait: "Hochformat",
  landscape: "Querformat",
  square: "Quadratisch",
};

/** Sides that differ by no more than this still count as square. */
const TOLERANCE = 1.05;

/** The orientation of an image (`null`: its size is unknown). */
export function orientationOf(width: number | null | undefined, height: number | null | undefined): Orientation | null {
  if (!width || !height) return null;
  if (width > height * TOLERANCE) return "landscape";
  if (height > width * TOLERANCE) return "portrait";
  return "square";
}
