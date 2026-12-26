import type { ReactNode } from "react";

import type { Mode } from "../hooks/useViewMode";

interface Tab {
  mode: Mode;
  label: string;
  icon: ReactNode;
}

/** 16 px line icon in the text colour. */
const icon = (...paths: string[]) => (
  <svg viewBox="0 0 24 24" className="size-4 shrink-0" fill="none" stroke="currentColor" strokeWidth={1.8}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {paths.map((d) => <path key={d} d={d} />)}
  </svg>
);

/** The ways to find images, the tools to sort and clean up, and the names (some catalog types). */
const TABS: Tab[] = [
  { mode: "catalog", label: "Katalog", icon: icon("M4 4h7v7H4z", "M13 4h7v7h-7z", "M4 13h7v7H4z", "M13 13h7v7h-7z") },
  { mode: "folders", label: "Ordner", icon: icon("M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z") },
  { mode: "prompts", label: "Prompts", icon: icon("M4 5h16v11H9l-5 4z", "M8 9h8", "M8 12h5") },
  { mode: "series", label: "Serien", icon: icon("M8 8h12v12H8z", "M4 16V4h12") },
  { mode: "topics", label: "Themen", icon: icon("M7 7m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0", "M17 7m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0", "M12 17m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0") },
  { mode: "map", label: "Karte", icon: icon("M9 4 3 6v14l6-2 6 2 6-2V4l-6 2z", "M9 4v14", "M15 6v14") },
  { mode: "artists", label: "Artists", icon: icon("M12 3a9 9 0 1 0 0 18c1.1 0 1.5-.8 1.5-1.5 0-.9-.6-1.2-.6-2 0-.8.7-1.5 1.6-1.5H17a4 4 0 0 0 4-4c0-4.4-4-9-9-9z", "M7.5 11h.01", "M10.5 7h.01", "M15 7.5h.01") },
  { mode: "works", label: "Figuren", icon: icon("M12 8m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0", "M6 20c0-3.3 2.7-6 6-6s6 2.7 6 6") },
  { mode: "duplicates", label: "Duplikate", icon: icon("M9 9h11v11H9z", "M15 9V4H4v11h5") },
  { mode: "names", label: "Namen", icon: icon("M3 12V4h8l10 10-8 8z", "M7.5 8.5h.01") },
];

const tabClass = (active: boolean) =>
  `flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[13px] font-medium ${
    active ? "bg-sky-600/30 text-white ring-1 ring-sky-500/60" : "text-neutral-400 hover:bg-neutral-800 hover:text-neutral-200"
  }`;

/**
 * The views of the app: one row in the header (narrow windows: icons only, scrolls).
 *
 * `topics`: the "Themen" tab is offered (the search by content is available);
 * `prompts`: the "Prompts" tab is offered (the catalog type has prompts);
 * `names`: the "Namen" and "Artists" tabs are offered (the catalog type takes tags from names);
 * `map`: the "Karte" tab is offered (the catalog type has `gps`).
 */
export function ModeTabs({
  mode,
  onChange,
  topics,
  prompts = true,
  names = false,
  map = false,
}: {
  mode: Mode;
  onChange: (mode: Mode) => void;
  topics: boolean;
  prompts?: boolean;
  names?: boolean;
  map?: boolean;
}) {
  const offered: Partial<Record<Mode, boolean>> = { topics, prompts, names, artists: names, works: names, map };
  return (
    <nav className="flex min-w-0 gap-0.5 overflow-x-auto" role="tablist" aria-label="Ansicht">
      {TABS.filter((tab) => offered[tab.mode] ?? true).map((tab) => (
        <button
          key={tab.mode}
          type="button"
          role="tab"
          aria-selected={mode === tab.mode}
          aria-label={tab.label}
          title={tab.label}
          className={tabClass(mode === tab.mode)}
          onClick={() => onChange(tab.mode)}
        >
          {tab.icon}
          <span className="hidden lg:inline">{tab.label}</span>
        </button>
      ))}
    </nav>
  );
}
