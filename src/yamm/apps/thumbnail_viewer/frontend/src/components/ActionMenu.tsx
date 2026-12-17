import { type MouseEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { useRequest } from "../hooks/useRequest";

/** A plain entry of an {@link ActionMenu}: closes the menu when clicked. */
export const MENU_ENTRY =
  "w-full rounded-md px-3 py-1.5 text-left text-sm text-neutral-100 hover:bg-neutral-800 disabled:text-neutral-500 disabled:hover:bg-transparent";

/**
 * A menu of the selection bar ("Bearbeiten ▾", …), opening upwards.
 *
 * The entries stay mounted while it is closed, so running jobs (upscaling) and their
 * state go on. A click on a button marked `data-closes` closes it, as do a click outside
 * and Escape; controls with choices (upscale factor, paste options) leave it open.
 */
export function ActionMenu({
  label,
  openRequest = 0,
  children,
}: {
  label: string;
  /** Open the menu whenever this changes (0: never), e.g. from the context menu. */
  openRequest?: number;
  /** the entries; a function gets the close function (for entries that close themselves) */
  children: ReactNode | ((close: () => void) => ReactNode);
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useRequest(openRequest, () => setOpen(true));

  useEffect(() => {
    if (!open) return;
    function onDown(event: globalThis.MouseEvent) {
      if (ref.current && !ref.current.contains(event.target as Node)) setOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  function onPanelClick(event: MouseEvent<HTMLDivElement>) {
    const button = (event.target as HTMLElement).closest("button");
    if (button?.dataset.closes !== undefined) setOpen(false);
  }

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-haspopup="true"
        className={`rounded-md border px-2.5 py-1 text-xs ${open ? "border-sky-600 text-sky-100" : "border-neutral-700 text-neutral-200"} hover:bg-neutral-800`}
      >
        {label} {open ? "▴" : "▾"}
      </button>
      <div
        role="group"
        aria-label={label}
        onClick={onPanelClick}
        className={`absolute right-0 bottom-full z-40 mb-1 w-80 max-w-[calc(100vw-1.5rem)] flex-col gap-0.5 rounded-lg border border-neutral-700 bg-neutral-900 p-1.5 shadow-xl ${open ? "flex" : "hidden"}`}
      >
        {typeof children === "function" ? children(() => setOpen(false)) : children}
      </div>
    </div>
  );
}

/** A labelled line inside a menu for controls with choices (upscaling, copy and paste). */
export function MenuLine({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-2 px-3 py-1.5 text-xs">
      {label && <span className="text-neutral-500">{label}</span>}
      {children}
    </div>
  );
}
