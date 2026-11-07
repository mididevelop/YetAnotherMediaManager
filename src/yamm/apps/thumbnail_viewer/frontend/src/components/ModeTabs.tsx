import type { Mode } from "../hooks/useViewMode";

const TABS: [Mode, string][] = [
  ["catalog", "Katalog"],
  ["folders", "Ordner"],
  ["prompts", "Prompts"],
  ["series", "Serien"],
  ["topics", "Themen"],
  ["duplicates", "Duplikate"],
];

const tabClass = (active: boolean) =>
  `flex-1 py-2.5 text-sm font-medium ${active ? "border-b-2 border-sky-500 text-white" : "text-neutral-400 hover:text-neutral-200"}`;

/** The views of the app, on top of the sidebar. */
/** `topics`: the "Themen" tab is offered (the search by content is available). */
export function ModeTabs({ mode, onChange, topics }: { mode: Mode; onChange: (mode: Mode) => void; topics: boolean }) {
  return (
    <div className="flex border-b border-neutral-800" role="tablist">
      {TABS.filter(([value]) => topics || value !== "topics").map(([value, label]) => (
        <button
          key={value}
          type="button"
          role="tab"
          aria-selected={mode === value}
          className={tabClass(mode === value)}
          onClick={() => onChange(value)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}
