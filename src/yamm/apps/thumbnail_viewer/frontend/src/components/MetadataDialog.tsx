import { useEffect, useState } from "react";
import { TEXT_FIELDS, type CatalogImage, type ImageEdit, type TextField } from "../types";

interface Props {
  images: CatalogImage[];
  busy: boolean;
  onSave: (change: ImageEdit) => void;
  onClose: () => void;
}

/** The common value of a field, or `null` when the images differ. */
function common(images: CatalogImage[], key: TextField): string | null {
  const values = new Set(images.map((img) => img[key] ?? ""));
  return values.size === 1 ? [...values][0] : null;
}

/**
 * Edit title, description, creator, publisher, rights and notes of one or several images
 * (Darktable's metadata editor). Only changed fields are saved; an emptied field is
 * cleared.
 */
export function MetadataDialog({ images, busy, onSave, onClose }: Props) {
  const [values, setValues] = useState<Partial<Record<TextField, string>>>({});

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // a field whose images differ stays untouched while it is left empty
  const effective = Object.fromEntries(
    Object.entries(values).filter(([key, value]) => value !== "" || common(images, key as TextField) !== null),
  ) as Partial<Record<TextField, string>>;
  const changed = Object.keys(effective).length > 0;

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Felder bearbeiten"
    >
      <form
        onClick={(e) => e.stopPropagation()}
        onSubmit={(e) => {
          e.preventDefault();
          if (changed) onSave(effective);
        }}
        className="flex w-full max-w-xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">
          Felder {images.length === 1 ? `von ${images[0].filename}` : `von ${images.length} Bildern`}
        </h2>
        {TEXT_FIELDS.map(({ key, label, multiline }) => {
          const shared = common(images, key);
          const value = values[key] ?? shared ?? "";
          const props = {
            value,
            placeholder: shared === null ? "(unterschiedlich – bleibt, solange leer)" : "",
            "aria-label": label,
            onChange: (e: { target: { value: string } }) => setValues((v) => ({ ...v, [key]: e.target.value })),
            className:
              "w-full rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1.5 outline-none focus:border-sky-500",
          };
          return (
            <label key={key} className="flex flex-col gap-1 text-neutral-300">
              <span className="flex items-center gap-2">
                {label}
                {key in effective && <span className="text-xs text-sky-400">geändert</span>}
              </span>
              {multiline ? <textarea rows={3} {...props} /> : <input {...props} />}
            </label>
          );
        })}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Abbrechen
          </button>
          <button
            type="submit"
            disabled={!changed || busy}
            className="rounded-md bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500 disabled:bg-neutral-700 disabled:text-neutral-400"
          >
            Speichern
          </button>
        </div>
      </form>
    </div>
  );
}
