import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";

/** Distance of the panel to the edges of the window. */
const MARGIN = 12;

/**
 * A menu of the filter bar ("Prompt ▾", "Datei ▾", …): its filters in a panel over the
 * images. The badge counts the filters set in it. A click outside and Escape close it.
 */
export function FilterMenu({
  label,
  count,
  title,
  children,
}: {
  label: string;
  /** filters set in this menu */
  count: number;
  title: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [left, setLeft] = useState(0);
  const ref = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  // below the button, moved to the left where it would leave the window
  useLayoutEffect(() => {
    if (!open) return;
    function place() {
      if (!ref.current || !panel.current) return;
      const button = ref.current.getBoundingClientRect().left;
      const room = document.documentElement.clientWidth - MARGIN - panel.current.offsetWidth - button;
      setLeft(Math.max(MARGIN - button, Math.min(0, room)));
    }
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function close() {
      // a bound typed but not applied yet is applied when its field is left
      const focused = document.activeElement;
      if (focused instanceof HTMLElement && panel.current?.contains(focused)) focused.blur();
      setOpen(false);
    }
    function onDown(event: MouseEvent) {
      if (!ref.current?.contains(event.target as Node)) close();
    }
    function onKey(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.stopPropagation(); // the grid would drop its selection
      close();
    }
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-haspopup="true"
        title={title}
        className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs ${open || count ? "border-sky-600 text-sky-100" : "border-neutral-700 text-neutral-300"} hover:bg-neutral-800`}
      >
        {label}
        {count > 0 && <span className="rounded-full bg-sky-600 px-1.5 text-[10px] leading-4 text-white">{count}</span>}
        <span aria-hidden="true">{open ? "▴" : "▾"}</span>
      </button>
      {open && (
        <div
          ref={panel}
          role="group"
          aria-label={`Filter ${label}`}
          style={{ left }}
          className="absolute top-full z-40 mt-1.5 flex max-h-[calc(100vh-11rem)] w-[25rem] max-w-[calc(100vw-1.5rem)] flex-col gap-2 overflow-y-auto rounded-lg border border-neutral-700 bg-neutral-900 p-3 text-xs shadow-xl"
        >
          {children}
        </div>
      )}
    </div>
  );
}

/** A line of a filter menu: what it filters and its control. */
export function MenuRow({ label, title, children }: { label: string; title?: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[5.5rem_minmax(0,1fr)] items-center gap-2" title={title}>
      <span className="text-neutral-400">{label}</span>
      {children}
    </div>
  );
}

/** Two fields of a range with a dash between them. */
export function Range({ label, children: [from, to] }: { label: string; children: [ReactNode, ReactNode] }) {
  return (
    <span className="flex items-center gap-1.5 text-neutral-400" role="group" aria-label={label}>
      {from}–{to}
    </span>
  );
}

/** A choice of a few values as one row of buttons; `base` is the one that filters nothing. */
export function Segments<T extends string>({
  label,
  value,
  base,
  options,
  onChange,
}: {
  label: string;
  value: T;
  base: T;
  options: { value: T; short: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <span role="group" aria-label={label} className="flex overflow-hidden rounded-md border border-neutral-700">
      {options.map((o) => {
        const on = o.value === value;
        const look = !on
          ? "bg-neutral-950 text-neutral-300 hover:bg-neutral-800"
          : o.value === base
            ? "bg-neutral-700 text-white"
            : "bg-sky-700 text-white";
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(o.value)}
            className={`flex-1 border-l border-neutral-700 px-2 py-1 first:border-l-0 ${look}`}
          >
            {o.short}
          </button>
        );
      })}
    </span>
  );
}
