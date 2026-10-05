import { formatDimensions } from "@yamm/ui";
import { catalogThumbnailUrl } from "../api";
import type { CatalogImage } from "../types";
import { COLOR_LABELS } from "./labels";
import { Stars } from "./Stars";

interface Props {
  image: CatalogImage;
  size: number;
  onOpen: () => void;
  onTag: (path: string) => void;
}

const dateFormat = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium" });

export function CatalogTile({ image, size, onOpen, onTag }: Props) {
  return (
    <figure
      className={`flex flex-col overflow-hidden rounded-lg border bg-neutral-900 ${image.rejected ? "border-red-900 opacity-60" : "border-neutral-800 hover:border-neutral-600"}`}
    >
      <button
        type="button"
        onClick={onOpen}
        title={image.path}
        className="flex items-center justify-center bg-[repeating-conic-gradient(#1c1c1c_0_25%,#141414_0_50%)] bg-[length:16px_16px]"
        style={{ height: size }}
      >
        <img
          src={catalogThumbnailUrl(image.id, size <= 256 ? 256 : 512)}
          alt={image.filename}
          loading="lazy"
          className="max-h-full max-w-full object-contain"
        />
      </button>
      <figcaption className="flex flex-col gap-1 p-2 text-xs">
        <div className="flex items-center gap-2">
          <Stars value={image.rating} />
          {image.color_labels.map((c) => (
            <span key={c} className={`size-2.5 rounded-full ${COLOR_LABELS[c]?.className ?? ""}`} />
          ))}
          <span className="ml-auto text-neutral-500">{formatDimensions(image.width, image.height)}</span>
        </div>
        <div className="flex justify-between gap-2 text-neutral-500">
          <span className="truncate" title={image.filename}>
            {image.filename}
          </span>
          {image.taken_at && <span className="shrink-0">{dateFormat.format(new Date(image.taken_at))}</span>}
        </div>
        {image.tags.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {image.tags.map((tag) => (
              <button
                key={tag}
                type="button"
                onClick={() => onTag(tag)}
                className="rounded bg-neutral-800 px-1.5 py-0.5 text-neutral-300 hover:bg-sky-700 hover:text-white"
                title="Nach diesem Tag filtern"
              >
                {tag.split("|").pop()}
              </button>
            ))}
          </div>
        )}
      </figcaption>
    </figure>
  );
}
