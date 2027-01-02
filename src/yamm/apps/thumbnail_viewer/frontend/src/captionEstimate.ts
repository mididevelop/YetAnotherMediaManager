/** How long the image model takes, for the dialog that starts it. */

/** seconds per image on a laptop CPU (Qwen3-VL 2B) at SMALL pixels; larger ones were not measured */
const SECONDS_ON_CPU = 20;
const SMALL = 448;
/** measured on the GPU of the upscale agent (RX 5500 XT, Qwen3.5 2B): image side, seconds */
const ON_GPU: readonly (readonly [number, number])[] = [
  [448, 1.5],
  [768, 4],
  [1024, 11],
];

/** Seconds per image on the GPU at this image side, between the measured sizes interpolated. */
export function gpuSeconds(side: number): number {
  const [first, last] = [ON_GPU[0], ON_GPU[ON_GPU.length - 1]];
  if (side <= first[0]) return first[1];
  for (let n = 1; n < ON_GPU.length; n++) {
    const [[fromSide, from], [toSide, to]] = [ON_GPU[n - 1], ON_GPU[n]];
    if (side <= toSide) return from + ((side - fromSide) / (toSide - fromSide)) * (to - from);
  }
  return last[1] * (side / last[0]) ** 2; // at least with the number of pixels
}

/** "etwa 4 s pro Bild (ca. 7 min)" for this many images of at most `side` pixels. */
export function captionDuration(images: number, side: number, gpu: boolean): string {
  const seconds = gpu ? gpuSeconds(side) : SECONDS_ON_CPU;
  const minutes = Math.ceil((images * seconds) / 60);
  const total = minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
  const about = !gpu && side > SMALL ? "mindestens" : "etwa";
  return `${about} ${Math.round(seconds)} s pro Bild (${about === "etwa" ? "ca." : about} ${total})`;
}
