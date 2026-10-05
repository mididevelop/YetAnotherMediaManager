import { thumbnailUrl } from "../api";
import { formatBytes, formatDimensions, parentDir } from "../format";
import type { FileInfo } from "../types";

interface Props {
  file: FileInfo;
  keep: boolean;
  selected: boolean;
  onToggle: () => void;
  onOpen: () => void;
  onSimilar: () => void;
}

export function ImageTile({ file, keep, selected, onToggle, onOpen, onSimilar }: Props) {
  return (
    <figure
      className={`group relative flex w-56 flex-col overflow-hidden rounded-lg border bg-neutral-950 transition ${
        selected ? "border-red-500 ring-2 ring-red-500/40" : "border-neutral-800 hover:border-neutral-600"
      }`}
    >
      <button
        type="button"
        onClick={onOpen}
        className="flex h-44 items-center justify-center bg-[repeating-conic-gradient(#1c1c1c_0_25%,#141414_0_50%)] bg-[length:16px_16px]"
        title="Vergrößern"
      >
        <img
          src={thumbnailUrl(file.path)}
          alt={file.name}
          loading="lazy"
          className={`max-h-44 max-w-full object-contain ${selected ? "opacity-50" : ""}`}
        />
      </button>

      <label className="absolute top-2 left-2 flex cursor-pointer items-center rounded-md bg-black/70 p-1.5">
        <input
          type="checkbox"
          checked={selected}
          onChange={onToggle}
          className="size-4 accent-red-500"
          aria-label={`${file.name} zum Löschen markieren`}
        />
      </label>
      {keep && (
        <span className="absolute top-2 right-2 rounded-md bg-emerald-600/90 px-2 py-0.5 text-xs font-medium text-white">
          Beste Qualität
        </span>
      )}

      <figcaption className="flex flex-col gap-0.5 p-2 text-xs">
        <span className="truncate font-medium text-neutral-100" title={file.name}>
          {file.name}
        </span>
        <span className="truncate font-mono text-neutral-500" title={file.path}>
          {parentDir(file.path)}
        </span>
        <span className="flex justify-between text-neutral-400">
          <span>{formatDimensions(file.width, file.height)}</span>
          <span>{formatBytes(file.size)}</span>
        </span>
        <button
          type="button"
          onClick={onSimilar}
          className="mt-1 self-start text-sky-400 hover:text-sky-300"
        >
          Ähnliche in DB suchen
        </button>
      </figcaption>
    </figure>
  );
}
