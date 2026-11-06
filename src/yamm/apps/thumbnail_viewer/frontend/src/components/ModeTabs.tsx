import type { Mode } from "../hooks/useViewMode";

const TABS: [Mode, string][] = [
  ["catalog", "Katalog"],
  ["folders", "Ordner"],
  ["prompts", "Prompts"],
  ["series", "Serien"],
  ["duplicates", "Duplikate"],
];

const tabClass = (active: boolean) =>
  `flex-1 py-2.5 text-sm font-medium ${active ? "border-b-2 border-sky-500 text-white" : "text-neutral-400 hover:text-neutral-200"}`;

/** The views of the app, on top of the sidebar. */
export function ModeTabs({ mode, onChange }: { mode: Mode; onChange: (mode: Mode) => void }) {
  return (
    <div className="flex border-b border-neutral-800" role="tablist">
      {TABS.map(([value, label]) => (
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
