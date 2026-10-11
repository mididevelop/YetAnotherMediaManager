import { useEffect, useRef } from "react";

interface Props {
  /** entries not loaded yet */
  remaining: number;
  pageSize: number;
  loading: boolean;
  /** no automatic loading (e.g. after an error: the button retries) */
  paused?: boolean;
  onLoad: () => void;
}

/**
 * Loads the next page automatically once the end of the list scrolls into view (a bit
 * before, so scrolling does not stop); the button stays for keyboard use and as fallback.
 */
export function LoadMore({ remaining, pageSize, loading, paused = false, onLoad }: Props) {
  const sentinel = useRef<HTMLDivElement>(null);
  const load = useRef(onLoad);
  load.current = onLoad;

  useEffect(() => {
    const element = sentinel.current;
    if (!element || loading || paused || remaining <= 0) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) load.current();
      },
      { rootMargin: "600px 0px" },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [loading, paused, remaining]);

  if (remaining <= 0) return null;
  return (
    <div ref={sentinel} className="flex justify-center py-6">
      <button
        type="button"
        onClick={onLoad}
        disabled={loading}
        className="rounded-lg border border-neutral-700 px-4 py-2 text-sm hover:bg-neutral-800 disabled:opacity-50"
      >
        {loading ? "lädt …" : `Weitere ${Math.min(pageSize, remaining)} laden`}
      </button>
    </div>
  );
}
