import { hasFeature } from "../../catalog";
import type { CatalogInfo } from "../../types";
import { KindSign } from "../KindSign";
import { FALLBACK_COLOR, when } from "./parts";

/** Short summary of a catalog in the list: its active options and the next maintenance. */
export function CatalogListItem({
  catalog,
  selected,
  onSelect,
}: {
  catalog: CatalogInfo;
  selected: boolean;
  onSelect: () => void;
}) {
  const hidden = catalog.hidden_dirs.length;
  // switched on but not offered by the type: not shown as an active option
  const splits = hasFeature(catalog, "folder_split");
  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        aria-pressed={selected}
        aria-label={`Katalog ${catalog.name}`}
        className={`grid w-full grid-cols-[0.75rem_1fr_auto] items-center gap-x-2.5 gap-y-0.5 rounded-lg border px-2 py-1.5 text-left ${
          selected ? "border-neutral-700 bg-neutral-800" : "border-transparent hover:bg-neutral-800/60"
        }`}
      >
        <span className="h-3 w-3 rounded-sm" style={{ background: catalog.color ?? FALLBACK_COLOR }} />
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="truncate">{catalog.name}</span>
          <KindSign kind={catalog.kind} />
        </span>
        {catalog.active ? (
          <span className="h-2 w-2 rounded-full bg-emerald-400" title="in Benutzung" />
        ) : (
          <span />
        )}
        <span className="col-start-2 col-end-4 flex gap-1.5 text-[11px] text-neutral-500">
          {catalog.protect_files && <span title="Dateischutz">🔒</span>}
          {catalog.folder_split && splits && <span title="Ordner aufteilen">⇶</span>}
          {catalog.hotfolder && splits && <span title="Hotfolder">📥</span>}
          {hidden > 0 && <span title={`${hidden} ausgeblendete Ordner`}>⊘{hidden}</span>}
          {catalog.maintenance_next && (
            <span className="ml-auto" title={`nächste Wartung ab ${when(catalog.maintenance_next)}`}>
              🧹 {new Date(catalog.maintenance_next).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" })}
            </span>
          )}
        </span>
      </button>
    </li>
  );
}
