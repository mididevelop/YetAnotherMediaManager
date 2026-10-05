import { useEffect } from "react";
import { imageUrl } from "../api";
import { formatBytes, formatDimensions } from "../format";
import type { FileInfo } from "../types";

interface Props {
  files: FileInfo[];
  index: number;
  onIndex: (index: number) => void;
  onClose: () => void;
}

export function Lightbox({ files, index, onIndex, onClose }: Props) {
  const file = files[index];

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
      if (event.key === "ArrowRight") onIndex((index + 1) % files.length);
      if (event.key === "ArrowLeft") onIndex((index - 1 + files.length) % files.length);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [files.length, index, onClose, onIndex]);

  if (!file) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex flex-col bg-black/95"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
    >
      <div className="flex items-center gap-4 px-4 py-3 text-sm text-neutral-300">
        <span className="font-mono">
          {index + 1}/{files.length}
        </span>
        <span className="truncate font-mono text-neutral-100">{file.path}</span>
        <span className="ml-auto whitespace-nowrap">
          {formatDimensions(file.width, file.height)} · {formatBytes(file.size)}
        </span>
        <span className="whitespace-nowrap text-neutral-500">← → blättern · Esc schließen</span>
      </div>
      <div className="flex min-h-0 flex-1 items-center justify-center p-4">
        <img
          src={imageUrl(file.path)}
          alt={file.name}
          className="max-h-full max-w-full object-contain"
          onClick={(e) => e.stopPropagation()}
        />
      </div>
    </div>
  );
}
