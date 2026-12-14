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
const ROWS: Tab[][] = [
  [
    { mode: "catalog", label: "Katalog", icon: icon("M4 4h7v7H4z", "M13 4h7v7h-7z", "M4 13h7v7H4z", "M13 13h7v7h-7z") },
    { mode: "folders", label: "Ordner", icon: icon("M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z") },
    { mode: "prompts", label: "Prompts", icon: icon("M4 5h16v11H9l-5 4z", "M8 9h8", "M8 12h5") },
  ],
  [
    { mode: "series", label: "Serien", icon: icon("M8 8h12v12H8z", "M4 16V4h12") },
    { mode: "topics", label: "Themen", icon: icon("M7 7m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0", "M17 7m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0", "M12 17m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0") },
    { mode: "duplicates", label: "Duplikate", icon: icon("M9 9h11v11H9z", "M15 9V4H4v11h5") },
  ],
  [
    { mode: "names", label: "Namen", icon: icon("M3 12V4h8l10 10-8 8z", "M7.5 8.5h.01") },
  ],
];

const tabClass = (active: boolean) =>
  `flex min-w-0 flex-1 items-center justify-center gap-1 rounded-md px-1 py-1.5 text-[13px] font-medium ${
    active ? "bg-sky-600/30 text-white ring-1 ring-sky-500/60" : "text-neutral-400 hover:bg-neutral-800 hover:text-neutral-200"
  }`;

/**
 * The views of the app, on top of the sidebar.
 *
 * `topics`: the "Themen" tab is offered (the search by content is available);
 * `prompts`: the "Prompts" tab is offered (the catalog type has prompts);
 * `names`: the "Namen" tab is offered (the catalog type takes tags from names).
 */
export function ModeTabs({
  mode,
  onChange,
  topics,
  prompts = true,
  names = false,
}: {
  mode: Mode;
  onChange: (mode: Mode) => void;
  topics: boolean;
  prompts?: boolean;
  names?: boolean;
}) {
  const offered: Partial<Record<Mode, boolean>> = { topics, prompts, names };
  return (
    <div className="flex flex-col gap-1 border-b border-neutral-800 p-2" role="tablist" aria-label="Ansicht">
      {ROWS.map((row) => row.filter((tab) => offered[tab.mode] ?? true)).filter((row) => row.length > 0).map((row, index) => (
        <div key={index} className="flex gap-1">
          {row.map((tab) => (
              <button
                key={tab.mode}
                type="button"
                role="tab"
                aria-selected={mode === tab.mode}
                className={tabClass(mode === tab.mode)}
                onClick={() => onChange(tab.mode)}
              >
                {tab.icon}
                <span className="truncate">{tab.label}</span>
              </button>
            ))}
        </div>
      ))}
    </div>
  );
}
