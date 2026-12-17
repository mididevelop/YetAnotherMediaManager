import { type MouseEvent, type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { type MenuPlace, placeMenu } from "../contextMenu";

interface Props {
  /** the point of the right click in the window */
  x: number;
  y: number;
  /** accessible name of the menu */
  label: string;
  onClose: () => void;
  children: ReactNode;
}

/**
 * A menu at a point of the window (right click), kept inside the window.
 *
 * A click on a button marked `data-closes` closes it, as do a click outside, Escape,
 * scrolling the page and resizing the window; controls with choices leave it open.
 */
export function ContextMenu({ x, y, label, onClose, children }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<MenuPlace | null>(null);

  // measured before it is painted: it never shows sticking out of the window
  useLayoutEffect(() => {
    const menu = ref.current;
    if (!menu) return;
    setPlace(placeMenu(x, y, menu.offsetWidth, menu.offsetHeight, window.innerWidth, window.innerHeight));
  }, [x, y]);

  useEffect(() => {
    ref.current?.querySelector<HTMLElement>("button:not(:disabled), select")?.focus({ preventScroll: true });
  }, [x, y]);

  useEffect(() => {
    const inside = (target: EventTarget | null) => target instanceof Node && ref.current?.contains(target);
    function onDown(event: globalThis.MouseEvent) {
      if (!inside(event.target)) onClose();
    }
    function onKey(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      onClose();
    }
    function onScroll(event: Event) {
      if (!inside(event.target)) onClose();
    }
    document.addEventListener("mousedown", onDown, true);
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onClose);
    window.addEventListener("blur", onClose);
    return () => {
      document.removeEventListener("mousedown", onDown, true);
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onClose);
      window.removeEventListener("blur", onClose);
    };
  }, [onClose]);

  function onClick(event: MouseEvent<HTMLDivElement>) {
    const button = (event.target as HTMLElement).closest("button");
    if (button?.dataset.closes !== undefined) onClose();
  }

  return (
    <div
      ref={ref}
      role="group"
      aria-label={label}
      onClick={onClick}
      onContextMenu={(e) => e.preventDefault()}
      style={place ? { left: place.left, top: place.top } : { left: x, top: y, visibility: "hidden" }}
      className="fixed z-50 flex max-h-[calc(100vh-0.5rem)] w-80 max-w-[calc(100vw-0.5rem)] flex-col gap-0.5 overflow-y-auto rounded-lg border border-neutral-700 bg-neutral-900 p-1.5 shadow-xl"
    >
      {children}
    </div>
  );
}
