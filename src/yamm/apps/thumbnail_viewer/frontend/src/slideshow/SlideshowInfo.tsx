import { COLOR_LABELS } from "../components/labels";
import { Stars } from "../components/Stars";
import type { CatalogImage } from "../types";

const dateFormat = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium" });

interface Props {
  image: CatalogImage;
  /** `12 / 340` */
  position: string;
  /** `short`: position and stars in a corner; `full`: a strip with the texts as well. */
  mode: "short" | "full";
  /** Whether the short overlay is shown (it fades out a while after each change). */
  visible: boolean;
}

/** Rating and color labels of `image`. */
function Marks({ image }: { image: CatalogImage }) {
  return (
    <span className="flex items-center gap-2">
      <Stars value={image.rating} className="text-base" />
      {image.color_labels.length > 0 && (
        <span className="flex gap-1" aria-label="Farblabels">
          {COLOR_LABELS.filter((c) => image.color_labels.includes(c.id)).map((c) => (
            <span key={c.id} title={c.name} className={`size-2.5 rounded-full ${c.className}`} />
          ))}
        </span>
      )}
    </span>
  );
}

/** The overlay of the shown image (`specs/diashow.md` 4.3, key `I`). */
export function SlideshowInfo({ image, position, mode, visible }: Props) {
  if (mode === "short") {
    return (
      <div
        aria-label="Bildinfo"
        aria-hidden={!visible}
        className={`pointer-events-none absolute right-4 bottom-4 flex items-center gap-3 rounded-md bg-black/60 px-3 py-1.5 text-sm text-white/90 transition-opacity duration-500 ${
          visible ? "opacity-100" : "opacity-0"
        }`}
      >
        <span className="tabular-nums">{position}</span>
        <Marks image={image} />
      </div>
    );
  }
  const title = image.title?.trim() || image.filename;
  const description = image.description?.trim();
  return (
    <div
      aria-label="Bildinfo"
      className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 via-black/60 to-transparent px-6 pt-12 pb-5 text-white/90"
    >
      <div className="flex items-baseline gap-4">
        <p className="min-w-0 truncate text-lg font-medium text-white">{title}</p>
        <span className="ml-auto shrink-0 text-sm tabular-nums text-white/70">{position}</span>
        <Marks image={image} />
      </div>
      {description && <p className="mt-1 line-clamp-3 max-w-4xl text-sm">{description}</p>}
      <p className="mt-1 truncate text-xs text-white/60">
        {image.taken_at && `${dateFormat.format(new Date(image.taken_at))} · `}
        {image.folder}
      </p>
    </div>
  );
}
