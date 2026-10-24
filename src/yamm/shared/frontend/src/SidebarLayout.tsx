import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";

/** Scrolled this far, the content shows a button back to the top. */
const TOP_BUTTON_FROM = 800;

/**
 * CSS variable with the height of a bar stuck to the bottom of the content (e.g. a
 * selection bar): the button back to the top stays above it.
 */
export const BOTTOM_BAR_VAR = "--yamm-bottom-bar";

interface Props {
  sidebar: ReactNode;
  children: ReactNode;
  /** Narrow screens: the sidebar is shown as a drawer over the content. */
  open?: boolean;
  /** Close the drawer (backdrop click, Escape). */
  onClose?: () => void;
  /** The scrolling content element (e.g. to keep a view's scroll position). */
  contentRef?: RefObject<HTMLDivElement | null>;
  /** Wide screens: the sidebar is hidden, the content takes the whole width. */
  collapsed?: boolean;
}

/**
 * Full-height two-column layout: fixed-width sidebar on the left, scrolling content.
 * Below the `lg` breakpoint the sidebar is a drawer, opened with a `SidebarToggle`;
 * above it the sidebar can be hidden (`collapsed`, toggled by the same button).
 * Scrolled down far, a button in the bottom right corner leads back to the top of the
 * content (above a bottom bar that sets {@link BOTTOM_BAR_VAR}).
 */
export function SidebarLayout({ sidebar, children, open = false, onClose, contentRef, collapsed = false }: Props) {
  const ownRef = useRef<HTMLDivElement>(null);
  const content = contentRef ?? ownRef;
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    if (!open || !onClose) return;
    const close = onClose;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") close();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <div className="flex h-dvh bg-neutral-950 text-neutral-100">
      {open && <div className="fixed inset-0 z-40 bg-black/60 lg:hidden" onClick={onClose} aria-hidden="true" />}
      <aside
        className={`fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] shrink-0 flex-col border-r border-neutral-800 bg-neutral-900 transition-[translate,visibility] duration-200 lg:static lg:z-auto lg:max-w-none lg:translate-x-0 ${open ? "translate-x-0" : "-translate-x-full max-lg:invisible"} ${collapsed ? "lg:hidden" : ""}`}
      >
        {sidebar}
      </aside>
      <div
        ref={content}
        className="min-w-0 flex-1 overflow-y-auto"
        onScroll={(e) => setScrolled(e.currentTarget.scrollTop > TOP_BUTTON_FROM)}
      >
        {children}
      </div>
      {scrolled && (
        <button
          type="button"
          onClick={() => content.current?.scrollTo({ top: 0, behavior: "smooth" })}
          style={{ bottom: `calc(var(${BOTTOM_BAR_VAR}, 0px) + 1rem)` }}
          className="fixed right-4 z-30 flex size-10 items-center justify-center rounded-full border border-neutral-600 bg-neutral-900/90 text-lg text-neutral-200 shadow-lg backdrop-blur hover:bg-neutral-800"
          title="Zum Anfang der Liste"
          aria-label="Nach oben"
        >
          ↑
        </button>
      )}
    </div>
  );
}

interface ToggleProps {
  open: boolean;
  onToggle: () => void;
  /** Wide screens: whether the sidebar is hidden (with `onCollapse`). */
  collapsed?: boolean;
  /** Wide screens: hide or show the sidebar; without it the button shows on narrow ones only. */
  onCollapse?: () => void;
}

const toggleClass = "rounded-md border border-neutral-700 px-2 py-1 text-lg leading-none text-neutral-200 hover:bg-neutral-800";

/**
 * Menu button: opens the sidebar drawer on narrow screens and, with `onCollapse`, hides
 * or shows the sidebar on wide ones.
 */
export function SidebarToggle({ open, onToggle, collapsed = false, onCollapse }: ToggleProps) {
  return (
    <>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        aria-label={open ? "Seitenleiste schließen" : "Seitenleiste öffnen"}
        className={`${toggleClass} lg:hidden`}
      >
        ☰
      </button>
      {onCollapse && (
        <button
          type="button"
          onClick={onCollapse}
          aria-expanded={!collapsed}
          aria-label={collapsed ? "Seitenleiste einblenden" : "Seitenleiste ausblenden"}
          title={collapsed ? "Seitenleiste einblenden" : "Seitenleiste ausblenden (mehr Platz für die Bilder)"}
          className={`${toggleClass} hidden lg:block ${collapsed ? "border-sky-700 text-sky-200" : ""}`}
        >
          ☰
        </button>
      )}
    </>
  );
}
