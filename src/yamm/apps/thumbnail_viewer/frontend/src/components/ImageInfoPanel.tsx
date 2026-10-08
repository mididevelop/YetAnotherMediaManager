import { cameraLine } from "../camera";
import type { CatalogImage } from "../types";
import { describeOriginal } from "../upscaled";
import { PromptPanel } from "./PromptPanel";

interface Props {
  image: CatalogImage;
  onSimilar: (image: CatalogImage) => void;
  onEditFields: (image: CatalogImage) => void;
  onShowPromptImages: (hash: string, label: string) => void;
  /** Show the original again (only for images showing their upscaled file). */
  onRestoreOriginal?: (image: CatalogImage) => void;
}

/** Below the full-size image: actions, camera data, descriptive fields and the prompt. */
export function ImageInfoPanel({ image, onSimilar, onEditFields, onShowPromptImages, onRestoreOriginal }: Props) {
  const camera = cameraLine(image);
  return (
    <div className="flex flex-col gap-3">
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-2 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => onSimilar(image)}
            className="rounded-md border border-emerald-800 px-2 py-0.5 text-xs text-emerald-200 hover:bg-emerald-900/50"
          >
            ≈ Ähnliche Bilder
          </button>
          <button
            type="button"
            onClick={() => onEditFields(image)}
            className="rounded-md border border-neutral-700 px-2 py-0.5 text-xs text-neutral-200 hover:bg-neutral-800"
          >
            ✎ Felder bearbeiten
          </button>
          {camera && (
            <span className="text-xs text-neutral-400" aria-label="Aufnahmedaten">
              📷 {camera}
            </span>
          )}
        </div>
        {image.original && (
          <p className="flex flex-wrap items-center gap-2 text-xs text-violet-200" title={image.original.path}>
            ⤢ {describeOriginal(image.original)}
            {onRestoreOriginal && (
              <button
                type="button"
                onClick={() => onRestoreOriginal(image)}
                className="rounded-md border border-violet-800 px-2 py-0.5 hover:bg-violet-900/50"
              >
                ↶ Original wiederherstellen
              </button>
            )}
          </p>
        )}
        {image.title && <p className="font-medium text-neutral-100">{image.title}</p>}
        {image.description && <p className="whitespace-pre-wrap text-neutral-300">{image.description}</p>}
        {(image.creator || image.publisher || image.rights || image.notes) && (
          <p className="flex flex-wrap gap-x-4 text-xs text-neutral-400">
            {image.creator && <span>Urheber: {image.creator}</span>}
            {image.publisher && <span>Herausgeber: {image.publisher}</span>}
            {image.rights && <span>Rechte: {image.rights}</span>}
            {image.notes && <span>Notizen: {image.notes}</span>}
          </p>
        )}
      </div>
      {image.prompt_id && <PromptPanel promptId={image.prompt_id} onShowImages={onShowPromptImages} />}
    </div>
  );
}
