import type { Orientation } from "../orientation";

/** Width and height of the drawn frame in a box of 15 units. */
const FRAMES: Record<Orientation, [number, number]> = {
  portrait: [8, 13],
  landscape: [13, 8],
  square: [10.5, 10.5],
};

/** A small frame in the shape of the image, before its size on a tile (named by the tooltip). */
export function OrientationSign({ orientation }: { orientation: Orientation }) {
  const [width, height] = FRAMES[orientation];
  return (
    <svg
      viewBox="0 0 15 15"
      aria-hidden="true"
      className="mr-1 inline-block size-[15px] align-[-3px] text-sky-300"
    >
      <rect
        x={(15 - width) / 2}
        y={(15 - height) / 2}
        width={width}
        height={height}
        rx="1.5"
        fill="currentColor"
        fillOpacity="0.25"
        stroke="currentColor"
        strokeWidth="1.4"
      />
    </svg>
  );
}
