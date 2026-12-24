import { useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { displayUrl, thumbnailUrl } from "./api";
import { formatBytes, formatDimensions, isPdfName, isVideoName } from "./format";
import type { FileInfo } from "./types";

/** One way to show an item (e.g. a RAW file's JPEG or its own preview). */
export interface LightboxView {
  label: string;
  src: string;
  title?: string;
}

/** A link shown in the lightbox info bar (opens in a new tab). */
export interface LightboxLink {
  label: string;
  href: string;
  title?: string;
}

/** A button in the info bar of a video: gets the second the player stands at. */
export interface LightboxVideoAction {
  label: string;
  title?: string;
  onTime: (seconds: number) => void;
}

/** Anything the lightbox can show: an image URL plus caption texts. */
export interface LightboxItem {
  key: string;
  src: string;
  /** A video: `src` is played, `poster` (a thumbnail) shows until it starts. */
  video?: boolean;
  /** A PDF: `src` is shown by the browser's PDF viewer. */
  pdf?: boolean;
  poster?: string;
  /** Shown instead of the default notice when the browser cannot play the video. */
  unplayable?: ReactNode;
  title: string;
  details?: string;
  links?: LightboxLink[];
  /** Side panel next to the image (below it on narrow screens), e.g. metadata and prompt. */
  panel?: ReactNode;
  /** Extra keys the page handles for this item, shown with the navigation hint. */
  keys?: string;
  /** Other ways to show the image, switched in the info bar (the first is shown first). */
  views?: LightboxView[];
  /** Buttons of a video that use the second it stands at (e.g. take it as the poster). */
  videoActions?: LightboxVideoAction[];
}

/** Lightbox items for files served by the shared media API (`/api/image`). */
export function fileItems(files: FileInfo[]): LightboxItem[] {
  return files.map((f) => ({
    key: f.path,
    src: displayUrl(f.path),
    video: isVideoName(f.path),
    pdf: isPdfName(f.path),
    poster: isVideoName(f.path) ? thumbnailUrl(f.path) : undefined,
    title: f.path,
    details: `${formatDimensions(f.width, f.height)} · ${formatBytes(f.size)}`,
  }));
}

/**
 * Plays a video; browsers cannot play every container/codec (avi, wmv, ...): then the poster
 * and a download link show, or `unplayable`. The browser always gets the first try: what it
 * plays depends on the browser, the system and its hardware decoders, which no rule knows.
 * A video whose picture cannot be decoded while its sound can (HEVC without a decoder)
 * raises no error but loads without a size: that counts as failed too.
 */
function VideoPlayer({ item, player }: { item: LightboxItem; player: RefObject<HTMLVideoElement | null> }) {
  const [failed, setFailed] = useState(false);
  if (failed && item.unplayable) return <>{item.unplayable}</>;
  if (failed) {
    return (
      <div className="flex max-h-full max-w-full flex-col items-center gap-3 text-center" onClick={(e) => e.stopPropagation()}>
        {item.poster && <img src={item.poster} alt={item.title} className="max-h-[60vh] max-w-full object-contain opacity-60" />}
        <p className="text-sm text-amber-200">Dieses Video kann der Browser nicht abspielen.</p>
        <a href={item.src} download className="rounded bg-violet-900/60 px-3 py-1 text-sm text-violet-100 hover:bg-violet-700">
          ⬇ Datei herunterladen
        </a>
      </div>
    );
  }
  return (
    <video
      ref={player}
      src={item.src}
      poster={item.poster}
      controls
      autoPlay
      onError={() => setFailed(true)}
      onLoadedMetadata={(e) => e.currentTarget.videoWidth === 0 && setFailed(true)}
      className="max-h-full max-w-full"
      onClick={(e) => e.stopPropagation()}
    />
  );
}

interface Props {
  items: LightboxItem[];
  index: number;
  onIndex: (index: number) => void;
  onClose: () => void;
}

export function Lightbox({ items, index, onIndex, onClose }: Props) {
  const item = items[index];
  // the chosen view belongs to one item: another item starts with its first view
  const [view, setView] = useState<{ key: string; index: number } | null>(null);
  const viewIndex = item && view?.key === item.key ? view.index : 0;
  const src = item?.views?.[viewIndex]?.src ?? item?.src;
  const player = useRef<HTMLVideoElement | null>(null);

  // before the first paint: a key pressed as soon as the lightbox shows already reaches it
  useLayoutEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target;
      // keys typed into a field (e.g. a dialog above the lightbox) are not for us
      if (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement) return;
      if (event.key === "Escape") {
        // taken: a dialog that opened the lightbox must not close on the same key
        event.preventDefault();
        onClose();
      }
      // a focused video uses the arrows to seek
      if (target instanceof HTMLVideoElement) return;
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
        {item.views && item.views.length > 1 && (
          <span className="flex shrink-0 overflow-hidden rounded border border-neutral-700" role="group" aria-label="Ansicht">
            {item.views.map((v, i) => (
              <button
                key={v.label}
                type="button"
                onClick={() => setView({ key: item.key, index: i })}
                title={v.title}
                aria-pressed={i === viewIndex}
                className={`whitespace-nowrap px-2 py-0.5 text-xs ${i === viewIndex ? "bg-violet-800 text-white" : "text-neutral-300 hover:bg-neutral-800"}`}
              >
                {v.label}
              </button>
            ))}
          </span>
        )}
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
        {item.video &&
          item.videoActions?.map((action) => (
            <button
              key={action.label}
              type="button"
              title={action.title}
              onClick={() => action.onTime(player.current?.currentTime ?? 0)}
              className="whitespace-nowrap rounded bg-violet-900/60 px-2 py-0.5 text-violet-100 hover:bg-violet-700"
            >
              {action.label}
            </button>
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
          {item.video ? (
            <VideoPlayer key={item.key} item={item} player={player} />
          ) : item.pdf ? (
            <iframe
              key={item.key}
              src={item.src}
              title={item.title}
              className="h-full w-full max-w-5xl rounded bg-white"
              onClick={(e) => e.stopPropagation()}
            />
          ) : (
            <img
              src={src}
              alt={item.title}
              className="max-h-full max-w-full object-contain"
              onClick={(e) => e.stopPropagation()}
            />
          )}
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
