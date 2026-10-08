import {
  fileItems,
  formatBytes,
  formatDimensions,
  Lightbox,
  mediaApi,
  thumbnailUrl,
  type FileInfo,
} from "@yamm/ui";
import { useEffect, useState } from "react";
import { gridColumns } from "../grid";
import type { CatalogJob } from "../types";
import { FolderImport } from "./ImportControls";

interface Props {
  folder: string | null;
  tileSize: number;
  onImported: (job: CatalogJob) => void;
}

/**
 * Read-only file system view of one folder (shared media API). Editing, upscaling and
 * the other catalog features need the folder in the catalog ("In Katalog aufnehmen").
 */
export function FolderView({ folder, tileSize, onImported }: Props) {
  const [images, setImages] = useState<FileInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lightbox, setLightbox] = useState<number | null>(null);

  useEffect(() => {
    if (!folder) return;
    let cancelled = false;
    setImages(null);
    setError(null);
    setLightbox(null);
    mediaApi
      .images(folder)
      .then((files) => !cancelled && setImages(files))
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [folder]);

  if (!folder) return <p className="py-16 text-center text-neutral-500">← Links einen Ordner auswählen.</p>;
  const totalBytes = images?.reduce((sum, f) => sum + f.size, 0) ?? 0;

  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="min-w-0 truncate text-sm text-neutral-400" title={folder}>
          <span className="font-mono">{folder}</span>
          {images && ` · ${images.length} Bilder · ${formatBytes(totalBytes)}`}
        </p>
        <span className="ml-auto flex items-center gap-3">
          <span className="text-xs text-neutral-500">
            Nur Ansicht – Bewerten, Taggen und Hochskalieren im Katalog
          </span>
          <FolderImport folder={folder} onImported={onImported} />
        </span>
      </div>
      {error && (
        <p className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>
      )}
      {!images && !error && <p className="py-16 text-center text-neutral-500">lädt …</p>}
      {images?.length === 0 && <p className="py-16 text-center text-neutral-500">Keine Bilder in diesem Ordner.</p>}
      {images && images.length > 0 && (
        <ul className="grid gap-3" style={{ gridTemplateColumns: gridColumns(tileSize) }}>
          {images.map((file, i) => (
            <li key={file.path}>
              <button
                type="button"
                onClick={() => setLightbox(i)}
                className="flex w-full flex-col overflow-hidden rounded-lg border border-neutral-800 bg-neutral-900 text-left hover:border-neutral-600"
                title={file.path}
              >
                <span
                  className="flex aspect-square w-full items-center justify-center bg-[repeating-conic-gradient(#1c1c1c_0_25%,#141414_0_50%)] bg-[length:16px_16px]"
                  style={{ maxHeight: tileSize }}
                >
                  <img
                    src={thumbnailUrl(file.path, tileSize <= 256 ? 256 : 512)}
                    alt={file.name}
                    loading="lazy"
                    className="max-h-full max-w-full object-contain"
                  />
                </span>
                <span className="flex flex-col gap-0.5 p-2 text-xs">
                  <span className="truncate text-neutral-100">{file.name}</span>
                  <span className="flex justify-between text-neutral-500">
                    <span>{formatDimensions(file.width, file.height)}</span>
                    <span>{formatBytes(file.size)}</span>
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {lightbox !== null && images && (
        <Lightbox items={fileItems(images)} index={lightbox} onIndex={setLightbox} onClose={() => setLightbox(null)} />
      )}
    </>
  );
}
