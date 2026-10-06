import { useState } from "react";
import type { MetadataClipboard, PasteOptions } from "../types";
import { COLOR_LABELS } from "./labels";

interface Props {
  /** Exactly one image selected: it can be copied. */
  canCopy: boolean;
  copied: MetadataClipboard | null;
  options: PasteOptions;
  busy: boolean;
  onCopy: () => void;
  onPaste: () => void;
  onOptions: (options: PasteOptions) => void;
}

/** One-line summary of copied metadata, e.g. "★3 · Rot · 2 Tags". */
export function describeCopied(copied: MetadataClipboard): string {
  const labels = copied.color_labels.map((c) => COLOR_LABELS[c]?.name ?? c).join("/");
  return [
    copied.rejected ? "abgelehnt" : `★${copied.rating}`,
    labels || "keine Farbe",
    copied.tags.length === 1 ? "1 Tag" : `${copied.tags.length} Tags`,
  ].join(" · ");
}

const PARTS: { key: keyof Omit<PasteOptions, "replace">; label: string }[] = [
  { key: "rating", label: "Bewertung" },
  { key: "rejected", label: "Abgelehnt-Status" },
  { key: "labels", label: "Farblabels" },
  { key: "tags", label: "Tags" },
  { key: "texts", label: "Felder (Titel, Beschreibung, …)" },
];

/** Darktable's metadata copy/paste: copy one image, paste chosen parts onto the selection. */
export function CopyPasteControls({ canCopy, copied, options, busy, onCopy, onPaste, onOptions }: Props) {
  const [open, setOpen] = useState(false);
  const nothing = !PARTS.some((p) => options[p.key]);
  return (
    <div className="relative flex items-center gap-1 text-xs">
      <button
        type="button"
        disabled={!canCopy}
        onClick={onCopy}
        title="Bewertung, Abgelehnt-Status, Farblabels und Tags des Bildes kopieren (Strg+C)"
        className="rounded-md border border-neutral-700 px-2.5 py-1 text-neutral-200 hover:bg-neutral-800 disabled:text-neutral-600"
      >
        Kopieren
      </button>
      <button
        type="button"
        disabled={!copied}
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        title={copied ? `Kopiert von ${copied.filename}: ${describeCopied(copied)}` : "Erst ein Bild kopieren"}
        className="rounded-md border border-neutral-700 px-2.5 py-1 text-neutral-200 hover:bg-neutral-800 disabled:text-neutral-600"
      >
        Einfügen ▾
      </button>
      {open && copied && (
        <div
          className="absolute right-0 bottom-full z-40 mb-1 w-72 rounded-lg border border-neutral-700 bg-neutral-900 p-3 shadow-xl"
          role="dialog"
          aria-label="Metadaten einfügen"
        >
          <p className="mb-2 text-neutral-400">
            Von <span className="font-mono text-neutral-200">{copied.filename}</span>: {describeCopied(copied)}
          </p>
          <fieldset className="mb-2 flex flex-col gap-1">
            {PARTS.map((part) => (
              <label key={part.key} className="flex items-center gap-2 text-neutral-200">
                <input
                  type="checkbox"
                  checked={options[part.key]}
                  onChange={(e) => onOptions({ ...options, [part.key]: e.target.checked })}
                />
                {part.label}
              </label>
            ))}
          </fieldset>
          <fieldset className="mb-3 flex gap-3 text-neutral-300" aria-label="Farblabels und Tags">
            <label className="flex items-center gap-1" title="zu vorhandenen Farblabels und Tags hinzufügen">
              <input type="radio" checked={!options.replace} onChange={() => onOptions({ ...options, replace: false })} />
              ergänzen
            </label>
            <label className="flex items-center gap-1" title="Farblabels und Tags genau wie kopiert setzen">
              <input type="radio" checked={options.replace} onChange={() => onOptions({ ...options, replace: true })} />
              ersetzen
            </label>
          </fieldset>
          <button
            type="button"
            disabled={busy || nothing}
            onClick={() => {
              setOpen(false);
              onPaste();
            }}
            className="w-full rounded-md bg-sky-600 px-3 py-1 font-medium text-white hover:bg-sky-500 disabled:bg-neutral-700 disabled:text-neutral-400"
          >
            Auf Auswahl einfügen (Strg+V)
          </button>
        </div>
      )}
    </div>
  );
}
