/** Columns of at least `tileSize` px; narrow screens still get two (`gap-3` is 12 px). */
export const gridColumns = (tileSize: number) =>
  `repeat(auto-fill, minmax(min(${tileSize}px, calc(50% - 6px)), 1fr))`;
