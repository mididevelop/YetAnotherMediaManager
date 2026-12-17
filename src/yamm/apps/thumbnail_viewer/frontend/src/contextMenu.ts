/** Where a context menu opens: the top left corner of the menu in the window. */
export interface MenuPlace {
  left: number;
  top: number;
}

/**
 * Place a menu of `width` × `height` at the point (`x`, `y`) of a window of `viewWidth` ×
 * `viewHeight`: right of and below the point; where it would stick out, on the other side
 * of the point; where it does not fit there either, at the edge (`margin` away).
 */
export function placeMenu(
  x: number,
  y: number,
  width: number,
  height: number,
  viewWidth: number,
  viewHeight: number,
  margin = 4,
): MenuPlace {
  return {
    left: placeAlong(x, width, viewWidth, margin),
    top: placeAlong(y, height, viewHeight, margin),
  };
}

function placeAlong(at: number, size: number, view: number, margin: number): number {
  if (at + size <= view - margin) return at;
  if (at - size >= margin) return at - size;
  return Math.max(margin, view - margin - size);
}
