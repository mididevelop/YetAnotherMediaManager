import { useEffect, useState } from "react";
import { formatDimensions, parentDir, thumbnailUrl, type FileInfo } from "@yamm/ui";
import { api } from "../api";
import type { Match } from "../types";

interface Props {
  file: FileInfo;
  maxDistance: number;
  onOpen: (files: FileInfo[], index: number) => void;
  onClose: () => void;
}

export function SimilarPanel({ file, maxDistance, onOpen, onClose }: Props) {
  const [matches, setMatches] = useState<Match[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setMatches(null);
    setError(null);
    api
      .similar(file.path, maxDistance)
      .then((m) => !cancelled && setMatches(m))
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [file.path, maxDistance]);

  const files = [file, ...(matches ?? []).map((m) => m.file)];

  return (
    <aside className="fixed inset-y-0 right-0 z-40 flex w-96 flex-col border-l border-neutral-800 bg-neutral-900 shadow-2xl">
      <header className="flex items-start gap-3 border-b border-neutral-800 p-4">
        <img src={thumbnailUrl(file.path, 128)} alt="" className="size-16 rounded object-cover" />
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold">Ähnliche Bilder (Datenbank)</h2>
          <p className="truncate font-mono text-xs text-neutral-400" title={file.path}>
            {file.name}
          </p>
          <p className="text-xs text-neutral-500">Cosine-Distanz ≤ {maxDistance.toFixed(3)}</p>
        </div>
        <button type="button" onClick={onClose} className="text-neutral-400 hover:text-white" aria-label="Schließen">
          ✕
        </button>
      </header>
      <div className="flex-1 overflow-y-auto p-2">
        {error && <p className="p-2 text-sm text-red-300">{error}</p>}
        {!matches && !error && <p className="p-2 text-sm text-neutral-400">Suche …</p>}
        {matches?.length === 0 && <p className="p-2 text-sm text-neutral-400">Keine ähnlichen Bilder gespeichert.</p>}
        {matches?.map((match, i) => (
          <button
            key={match.file.path}
            type="button"
            onClick={() => onOpen(files, i + 1)}
            className="flex w-full items-center gap-3 rounded-lg p-2 text-left hover:bg-neutral-800"
          >
            <img src={thumbnailUrl(match.file.path, 128)} alt="" loading="lazy" className="size-14 rounded object-cover" />
            <div className="min-w-0 flex-1 text-xs">
              <p className="truncate text-neutral-100">{match.file.name}</p>
              <p className="truncate font-mono text-neutral-500">{parentDir(match.file.path)}</p>
              <p className="text-neutral-400">{formatDimensions(match.file.width, match.file.height)}</p>
            </div>
            <span className="font-mono text-xs text-sky-300">{((1 - match.distance) * 100).toFixed(1)} %</span>
          </button>
        ))}
      </div>
    </aside>
  );
}
