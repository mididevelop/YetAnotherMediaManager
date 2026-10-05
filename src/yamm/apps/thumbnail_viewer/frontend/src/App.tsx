import { useEffect, useState } from "react";
import {
  DirectoryPicker,
  formatBytes,
  formatDimensions,
  Lightbox,
  mediaApi,
  SidebarLayout,
  thumbnailUrl,
  type FileInfo,
} from "@yamm/ui";

const FOLDER_KEY = "yamm.thumbnails.folder";
const SIZE_KEY = "yamm.thumbnails.size";

function load(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function save(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // storage unavailable (private mode): preference just isn't remembered
  }
}

export default function App() {
  const [folder, setFolder] = useState<string | null>(() => load(FOLDER_KEY));
  const [tileSize, setTileSize] = useState(() => Number(load(SIZE_KEY)) || 200);
  const [images, setImages] = useState<FileInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lightbox, setLightbox] = useState<number | null>(null);

  useEffect(() => {
    if (!folder) return;
    let cancelled = false;
    setImages(null);
    setError(null);
    mediaApi
      .images(folder)
      .then((files) => !cancelled && setImages(files))
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [folder]);

  function selectFolder(path: string) {
    setFolder(path);
    setLightbox(null);
    save(FOLDER_KEY, path);
  }

  function changeSize(size: number) {
    setTileSize(size);
    save(SIZE_KEY, String(size));
  }

  const totalBytes = images?.reduce((sum, f) => sum + f.size, 0) ?? 0;

  return (
    <SidebarLayout sidebar={<DirectoryPicker selected={folder} onSelect={selectFolder} />}>
      <header className="sticky top-0 z-30 flex flex-wrap items-center gap-4 border-b border-neutral-800 bg-neutral-950/90 px-6 py-4 backdrop-blur">
        <div className="min-w-0 flex-1">
          <h1 className="text-xl font-semibold">YAMM Thumbnail Viewer</h1>
          <p className="truncate font-mono text-sm text-neutral-400" title={folder ?? undefined}>
            {folder ?? "Kein Ordner gewählt"}
          </p>
        </div>
        {images && (
          <span className="text-sm text-neutral-400">
            {images.length} Bilder · {formatBytes(totalBytes)}
          </span>
        )}
        <label className="flex items-center gap-2 text-sm text-neutral-400">
          Größe
          <input
            type="range"
            min={120}
            max={400}
            step={20}
            value={tileSize}
            onChange={(e) => changeSize(Number(e.target.value))}
            className="w-32 accent-sky-500"
          />
        </label>
      </header>

      <main className="px-6 py-6">
        {!folder && (
          <p className="py-16 text-center text-neutral-500">← Links einen Ordner auswählen.</p>
        )}
        {error && (
          <p className="rounded-lg border border-red-900 bg-red-950/60 px-4 py-2 text-sm text-red-200">{error}</p>
        )}
        {folder && !images && !error && <p className="py-16 text-center text-neutral-500">lädt …</p>}
        {images?.length === 0 && (
          <p className="py-16 text-center text-neutral-500">Keine Bilder in diesem Ordner.</p>
        )}
        {images && images.length > 0 && (
          <ul
            className="grid gap-3"
            style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${tileSize}px, 1fr))` }}
          >
            {images.map((file, i) => (
              <li key={file.path}>
                <button
                  type="button"
                  onClick={() => setLightbox(i)}
                  className="group flex w-full flex-col overflow-hidden rounded-lg border border-neutral-800 bg-neutral-900 text-left hover:border-neutral-600"
                  title={file.path}
                >
                  <span
                    className="flex items-center justify-center bg-[repeating-conic-gradient(#1c1c1c_0_25%,#141414_0_50%)] bg-[length:16px_16px]"
                    style={{ height: tileSize }}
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
      </main>

      {lightbox !== null && images && (
        <Lightbox files={images} index={lightbox} onIndex={setLightbox} onClose={() => setLightbox(null)} />
      )}
    </SidebarLayout>
  );
}
