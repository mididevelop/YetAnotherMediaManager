import { useEffect, type ReactNode } from "react";
import { imageUrl } from "./api";
import { formatBytes, formatDimensions } from "./format";
import type { FileInfo } from "./types";

/** A link shown in the lightbox info bar (opens in a new tab). */
export interface LightboxLink {
  label: string;
  href: string;
  title?: string;
}

/** Anything the lightbox can show: an image URL plus caption texts. */
export interface LightboxItem {
  key: string;
  src: string;
  title: string;
  details?: string;
  links?: LightboxLink[];
  /** Extra content below the image (e.g. the generation prompt). */
  panel?: ReactNode;
}

/** Lightbox items for files served by the shared media API (`/api/image`). */
export function fileItems(files: FileInfo[]): LightboxItem[] {
  return files.map((f) => ({
    key: f.path,
    src: imageUrl(f.path),
    title: f.path,
    details: `${formatDimensions(f.width, f.height)} · ${formatBytes(f.size)}`,
  }));
}

interface Props {
  items: LightboxItem[];
  index: number;
  onIndex: (index: number) => void;
  onClose: () => void;
}

export function Lightbox({ items, index, onIndex, onClose }: Props) {
  const item = items[index];

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target;
      // keys typed into a field (e.g. a dialog above the lightbox) are not for us
      if (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement) return;
      if (event.key === "Escape") onClose();
      if (event.key === "ArrowRight") onIndex((index + 1) % items.length);
      if (event.key === "ArrowLeft") onIndex((index - 1 + items.length) % items.length);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [items.length, index, onClose, onIndex]);

  if (!item) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex flex-col bg-black/95"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
    >
      <div className="flex items-center gap-4 px-4 py-3 text-sm text-neutral-300">
        <span className="font-mono">
          {index + 1}/{items.length}
        </span>
        <span className="truncate font-mono text-neutral-100">{item.title}</span>
        {item.details && <span className="ml-auto whitespace-nowrap">{item.details}</span>}
        {item.links?.map((link) => (
          <a
            key={link.href}
            href={link.href}
            target="_blank"
            rel="noreferrer"
            title={link.title}
            onClick={(e) => e.stopPropagation()}
            className={`${item.details ? "" : "ml-auto "}whitespace-nowrap rounded bg-violet-900/60 px-2 py-0.5 text-violet-100 hover:bg-violet-700`}
          >
            {link.label}
          </a>
        ))}
        <span className="whitespace-nowrap text-neutral-500">← → blättern · Esc schließen</span>
      </div>
      <div className="flex min-h-0 flex-1 items-center justify-center p-4">
        <img
          src={item.src}
          alt={item.title}
          className="max-h-full max-w-full object-contain"
          onClick={(e) => e.stopPropagation()}
        />
      </div>
      {item.panel && (
        <div
          className="max-h-[32vh] shrink-0 overflow-y-auto border-t border-neutral-800 bg-neutral-950/90 px-4 py-3"
          onClick={(e) => e.stopPropagation()}
        >
          {item.panel}
        </div>
      )}
    </div>
  );
}
