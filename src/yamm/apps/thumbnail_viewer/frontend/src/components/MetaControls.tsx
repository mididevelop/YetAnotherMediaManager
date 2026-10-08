import type { CatalogImage, ImageEdit } from "../types";
import { COLOR_LABELS } from "./labels";
import { Stars } from "./Stars";

interface Props {
  selected: CatalogImage[];
  busy: boolean;
  onEdit: (edit: ImageEdit) => void;
}

const rateTitle = (n: number) => `${n} Sterne für die Auswahl`;

/** Reject flag, rating and color labels for the whole selection (reject first, as in Darktable). */
export function MetaControls({ selected, busy, onEdit }: Props) {
  const rating = selected.every((img) => img.rating === selected[0]?.rating) ? (selected[0]?.rating ?? 0) : 0;
  const allRejected = selected.length > 0 && selected.every((img) => img.rejected);
  const someRejected = !allRejected && selected.some((img) => img.rejected);
  return (
    <div className={`flex flex-wrap items-center gap-3 ${busy ? "pointer-events-none opacity-60" : ""}`}>
      <span className="flex items-center gap-2" role="group" aria-label="Bewertung der Auswahl">
        <button
          type="button"
          onClick={() => onEdit({ rejected: !allRejected })}
          aria-pressed={allRejected}
          title={allRejected ? "Ablehnung aufheben (R)" : "Ablehnen (R)"}
          className={`rounded-md border px-2 py-0.5 text-xs font-medium ${
            allRejected
              ? "border-red-500 bg-red-700/70 text-white hover:bg-red-600/70"
              : "border-red-900 text-red-300 hover:bg-red-950"
          }`}
        >
          ⊘ {allRejected ? "abgelehnt" : someRejected ? "alle ablehnen" : "ablehnen"}
        </button>
        <Stars
          value={rating}
          onChange={(value) => onEdit({ rating: value })}
          title={rateTitle}
          className={allRejected ? "opacity-40" : ""}
        />
      </span>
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
    </div>
  );
}
