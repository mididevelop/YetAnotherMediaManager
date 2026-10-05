import type { CatalogImage, ImageEdit } from "../types";
import { COLOR_LABELS } from "./labels";
import { Stars } from "./Stars";

interface Props {
  selected: CatalogImage[];
  busy: boolean;
  onEdit: (edit: ImageEdit) => void;
}

const rateTitle = (n: number) => `${n} Sterne für die Auswahl`;

/** Rating, color labels and reject flag for the whole selection. */
export function MetaControls({ selected, busy, onEdit }: Props) {
  const rating = selected.every((img) => img.rating === selected[0]?.rating) ? (selected[0]?.rating ?? 0) : 0;
  const allRejected = selected.length > 0 && selected.every((img) => img.rejected);
  return (
    <div className={`flex items-center gap-3 ${busy ? "pointer-events-none opacity-60" : ""}`}>
      <Stars value={rating} onChange={(value) => onEdit({ rating: value })} title={rateTitle} />
      <span className="flex items-center gap-1" role="group" aria-label="Farblabels der Auswahl">
        {COLOR_LABELS.map((c) => {
          const all = selected.length > 0 && selected.every((img) => img.color_labels.includes(c.id));
          return (
            <button
              key={c.id}
              type="button"
              title={`${c.name} ${all ? "entfernen" : "setzen"}`}
              aria-pressed={all}
              onClick={() => onEdit(all ? { remove_labels: [c.id] } : { add_labels: [c.id] })}
              className={`size-4 rounded-full ${c.className} ${all ? "ring-2 ring-white" : "opacity-40 hover:opacity-80"}`}
            />
          );
        })}
      </span>
      <button
        type="button"
        onClick={() => onEdit({ rejected: !allRejected })}
        aria-pressed={allRejected}
        className={`rounded-md border px-2 py-0.5 text-xs ${allRejected ? "border-red-600 bg-red-900/50 text-red-100" : "border-neutral-700 text-neutral-300 hover:bg-neutral-800"}`}
      >
        ⊘ {allRejected ? "abgelehnt" : "ablehnen"}
      </button>
    </div>
  );
}
