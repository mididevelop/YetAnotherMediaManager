import { catalogThumbnailUrl } from "../api";
import type { CatalogImage } from "../types";

interface Props {
  source: CatalogImage;
  /** False: the source has no stored embedding yet. */
  indexed: boolean;
  onScanDuplicates: (folder: string) => void;
}

/** Head of the similarity view: the source image, or a hint to scan its folder first. */
export function SimilarBanner({ source, indexed, onScanDuplicates }: Props) {
  return (
    <div
      className="mb-4 flex items-center gap-3 rounded-lg border border-emerald-900 bg-emerald-950/30 p-3 text-sm text-neutral-200"
      role="status"
    >
      <img src={catalogThumbnailUrl(source.id)} alt="" className="size-16 shrink-0 rounded bg-neutral-800 object-cover" />
      {indexed ? (
        <span>
          Ähnlich zu <strong>{source.filename}</strong>, ähnlichste zuerst. Von den übrigen Filtern gilt hier nur der
          für abgelehnte Bilder; die Schwelle stellt der Regler in der Filterleiste ein.
        </span>
      ) : (
        <span>
          <strong>{source.filename}</strong> wurde noch nicht analysiert – neue Bilder werden nach dem Import
          im Hintergrund analysiert (Fortschritt im Tab „Duplikate“), sonst hilft ein Duplikat-Scan seines Ordners.{" "}
          <button type="button" onClick={() => onScanDuplicates(source.folder)} className="text-sky-400 hover:text-sky-300">
            Ordner auf Duplikate scannen →
          </button>
        </span>
      )}
    </div>
  );
}
