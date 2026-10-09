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
  /** Side panel next to the image (below it on narrow screens), e.g. metadata and prompt. */
  panel?: ReactNode;
  /** Extra keys the page handles for this item, shown with the navigation hint. */
  keys?: string;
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
  const step = (delta: number) => onIndex((index + delta + items.length) % items.length);
  const arrow =
    "absolute top-1/2 z-10 -translate-y-1/2 rounded-full bg-neutral-900/70 px-3 py-2 text-2xl leading-none text-neutral-300 hover:bg-neutral-800 hover:text-white";
  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-neutral-950" role="dialog" aria-modal="true">
      <div className="flex items-center gap-3 border-b border-neutral-900 px-4 py-2.5 text-sm text-neutral-300">
        <span className="shrink-0 font-mono text-neutral-500">
          {index + 1}/{items.length}
        </span>
        <span className="min-w-0 truncate font-mono text-neutral-100" title={item.title}>
          {item.title}
        </span>
        {item.details && <span className="hidden whitespace-nowrap text-neutral-400 sm:inline">{item.details}</span>}
        {item.links?.map((link) => (
          <a
            key={link.href}
            href={link.href}
            target="_blank"
            rel="noreferrer"
            title={link.title}
            className="whitespace-nowrap rounded bg-violet-900/60 px-2 py-0.5 text-violet-100 hover:bg-violet-700"
          >
            {link.label}
          </a>
        ))}
        <span className="ml-auto hidden whitespace-nowrap text-xs text-neutral-600 md:inline">
          ← → blättern{item.keys ? ` · ${item.keys}` : ""} · Esc schließen
        </span>
        <button
          type="button"
          onClick={onClose}
          className="ml-auto shrink-0 rounded-md px-2 py-0.5 text-lg leading-none text-neutral-400 hover:bg-neutral-800 hover:text-white md:ml-0"
          aria-label="Schließen"
        >
          ✕
        </button>
      </div>
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
        {/* a click beside the image closes, like before */}
        <div className="relative flex min-h-0 flex-1 items-center justify-center p-2 sm:p-4" onClick={onClose}>
          <img
            src={item.src}
            alt={item.title}
            className="max-h-full max-w-full object-contain"
            onClick={(e) => e.stopPropagation()}
          />
          {items.length > 1 && (
            <>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  step(-1);
                }}
                className={`${arrow} left-2`}
                aria-label="Vorheriges Bild"
              >
                ‹
              </button>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  step(1);
                }}
                className={`${arrow} right-2`}
                aria-label="Nächstes Bild"
              >
                ›
              </button>
            </>
          )}
        </div>
        {item.panel && (
          <aside className="max-h-[45vh] shrink-0 overflow-y-auto border-t border-neutral-800 bg-neutral-900 p-4 lg:max-h-none lg:w-96 lg:border-t-0 lg:border-l">
            {item.panel}
          </aside>
        )}
      </div>
    </div>
  );
}
