import { useEffect, type ReactNode } from "react";

interface Props {
  sidebar: ReactNode;
  children: ReactNode;
  /** Narrow screens: the sidebar is shown as a drawer over the content. */
  open?: boolean;
  /** Close the drawer (backdrop click, Escape). */
  onClose?: () => void;
}

/**
 * Full-height two-column layout: fixed-width sidebar on the left, scrolling content.
 * Below the `lg` breakpoint the sidebar is a drawer, opened with a `SidebarToggle`.
 */
export function SidebarLayout({ sidebar, children, open = false, onClose }: Props) {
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
        className={`fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] shrink-0 flex-col border-r border-neutral-800 bg-neutral-900 transition-[translate,visibility] duration-200 lg:static lg:z-auto lg:max-w-none lg:translate-x-0 ${open ? "translate-x-0" : "-translate-x-full max-lg:invisible"}`}
      >
        {sidebar}
      </aside>
      <div className="min-w-0 flex-1 overflow-y-auto">{children}</div>
    </div>
  );
}

interface ToggleProps {
  open: boolean;
  onToggle: () => void;
}

/** Menu button that opens the sidebar drawer; hidden where the sidebar is always shown. */
export function SidebarToggle({ open, onToggle }: ToggleProps) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={open}
      aria-label={open ? "Seitenleiste schließen" : "Seitenleiste öffnen"}
      className="rounded-md border border-neutral-700 px-2 py-1 text-lg leading-none text-neutral-200 hover:bg-neutral-800 lg:hidden"
    >
      ☰
    </button>
  );
}
