import { formatDimensions } from "@yamm/ui";
import { useEffect, useState } from "react";
import { catalogDisplayUrl, catalogThumbnailUrl } from "../api";
import { editForKey, isTyping } from "../keys";
import type { CatalogImage, ImageEdit } from "../types";
import { COLOR_LABELS } from "./labels";
import { Stars } from "./Stars";

interface Props {
  /** 2–4 images, shown side by side (current state, edits show up at once). */
  images: CatalogImage[];
  onEdit: (ids: number[], edit: ImageEdit) => void;
  onClose: () => void;
}

const rateTitle = (n: number, active: boolean) => (active ? "Bewertung entfernen" : `${n} Sterne vergeben`);

/**
 * Darktable's culling: several images next to each other to pick the best one. The
 * active image (click, ← →) gets the keys 0–5, R and F1–F5.
 */
export function CompareView({ images, onEdit, onClose }: Props) {
  const [active, setActive] = useState(0);
  const current = images[Math.min(active, images.length - 1)];

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (isTyping(event)) return;
      if (event.key === "Escape") onClose();
      else if (event.key === "ArrowRight" || event.key === "ArrowDown") {
        event.preventDefault();
        setActive((a) => (a + 1) % images.length);
      } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
        event.preventDefault();
        setActive((a) => (a - 1 + images.length) % images.length);
      } else if (current) {
        const edit = editForKey(event, [current]);
        if (edit) {
          event.preventDefault();
          onEdit([current.id], edit);
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [images.length, current, onEdit, onClose]);

  const columns = images.length <= 2 ? images.length : 2;

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-neutral-950" role="dialog" aria-modal="true" aria-label="Vergleich">
      <div className="flex items-center gap-4 px-4 py-3 text-sm text-neutral-300">
        <span className="font-medium text-neutral-100">Vergleich · {images.length} Bilder</span>
        <span className="text-neutral-500">Klick / ← → wählt aktives Bild · 0–5 / R / F1–F5 bewerten</span>
        <button
          type="button"
          onClick={onClose}
          className="ml-auto rounded-md border border-neutral-700 px-2 py-0.5 hover:bg-neutral-800"
        >
          Esc schließen
        </button>
      </div>
      <div
        className="grid min-h-0 flex-1 gap-2 p-2"
        style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`, gridAutoRows: "minmax(0, 1fr)" }}
      >
        {images.map((img, i) => {
          const isActive = img.id === current?.id;
          return (
            <figure
              key={img.id}
              onClick={() => setActive(i)}
              aria-current={isActive}
              aria-label={img.filename}
              className={`flex min-h-0 flex-col overflow-hidden rounded-lg border bg-black ${
                isActive ? "border-amber-400 ring-2 ring-amber-400/50" : "border-neutral-800"
              }`}
            >
              <div className="flex min-h-0 flex-1 items-center justify-center p-1">
                {/* filling the cell makes small images comparable too */}
                <img
                  src={img.media_type === "image" ? catalogDisplayUrl(img.id) : catalogThumbnailUrl(img.id, 512)}
                  alt={img.filename}
                  className={`h-full w-full object-contain ${img.rejected ? "opacity-40" : ""}`}
                />
              </div>
              <figcaption className="flex flex-wrap items-center gap-3 border-t border-neutral-800 px-3 py-1.5 text-xs text-neutral-300">
                <span className="truncate font-mono text-neutral-100" title={img.path}>
                  {img.filename}
                </span>
                <Stars value={img.rating} onChange={(rating) => onEdit([img.id], { rating })} title={rateTitle} />
                <span className="flex gap-1">
                  {COLOR_LABELS.filter((c) => img.color_labels.includes(c.id)).map((c) => (
                    <span key={c.id} className={`size-2.5 rounded-full ${c.className}`} title={c.name} />
                  ))}
                </span>
                {img.rejected && <span className="text-red-300">⊘ abgelehnt</span>}
                <span className="ml-auto text-neutral-500">{formatDimensions(img.width, img.height)}</span>
              </figcaption>
            </figure>
          );
        })}
      </div>
    </div>
  );
}
