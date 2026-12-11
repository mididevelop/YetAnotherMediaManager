import { useState } from "react";
import { hasFeature } from "../../catalog";
import { kindInfo } from "../../catalogKinds";
import type { CatalogInfo, CatalogUpdate } from "../../types";
import { Section, Toggle } from "./parts";

/** Numbered folders (splitting, hotfolder, images per folder) and the folders the folder view hides. */
export function FoldersTab({ catalog, onSave }: { catalog: CatalogInfo; onSave: (patch: CatalogUpdate) => void }) {
  const [limit, setLimit] = useState(String(catalog.folder_limit));
  const limitUsed = catalog.folder_split || catalog.hotfolder;
  const offered = hasFeature(catalog, "folder_split");
  const stored = [catalog.folder_split && "⇶ Ordner aufteilen", catalog.hotfolder && "📥 Hotfolder"].filter(Boolean);
  return (
    <div className="grid grid-cols-1 gap-x-6 gap-y-5 md:grid-cols-2">
      <Section title="Nummerierte Ordner">
        {!offered ? (
          <>
            <p className="text-xs text-neutral-500">
              Der Katalogtyp „{kindInfo(catalog.kind).label}“ teilt keine Ordner auf und hat keinen Hotfolder.
            </p>
            {stored.length > 0 && (
              <p className="text-xs text-amber-300">
                {stored.join(", ")}: Bleibt gespeichert, wirkt in diesem Katalogtyp nicht.
              </p>
            )}
          </>
        ) : (
          <>
            <Toggle
              checked={catalog.folder_split}
              onChange={(folder_split) => onSave({ folder_split })}
              label="⇶ Ordner aufteilen"
              hint="Nummerierte Ordner (NN_name) in der Ordneransicht auf eine Höchstzahl Bilder aufteilen"
            />
            <Toggle
              checked={catalog.hotfolder}
              onChange={(hotfolder) => onSave({ hotfolder })}
              label="📥 Hotfolder"
              hint="Ein überwachter Ordner „hotfolder“ entpackt Zips und sortiert die Bilder in die nummerierten Ordner daneben"
            />
            <label
              className={`flex items-center gap-1.5 pl-6 ${limitUsed ? "" : "text-neutral-500"}`}
              title="Höchstzahl Bilder je nummeriertem Ordner (Hotfolder, Ordner aufteilen)"
            >
              <input
                type="number"
                min={1}
                value={limit}
                onChange={(e) => setLimit(e.target.value)}
                onBlur={() => {
                  const value = Number.parseInt(limit, 10);
                  if (Number.isInteger(value) && value >= 1 && value !== catalog.folder_limit) onSave({ folder_limit: value });
                  else setLimit(String(catalog.folder_limit));
                }}
                onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                className="w-20 rounded border border-neutral-700 bg-neutral-950 px-1 py-0.5 text-neutral-100"
                aria-label="Bilder je Ordner"
              />
              Bilder je Ordner
            </label>
          </>
        )}
      </Section>
      <Section title="Ausgeblendete Ordner">
        <p className="text-xs text-neutral-500">
          In der Ordneransicht dieses Katalogs nicht gezeigt (samt Unterordnern). Ein- und ausblenden geht auch direkt im
          Ordnerbaum.
        </p>
        {catalog.hidden_dirs.length === 0 ? (
          <p className="text-xs text-neutral-500">Keine.</p>
        ) : (
          <ul className="flex flex-wrap gap-1.5 text-xs">
            {catalog.hidden_dirs.map((path) => (
              <li key={path} className="flex items-center gap-1 rounded bg-neutral-800 py-0.5 pr-1 pl-2 font-mono">
                {path}
                <button
                  type="button"
                  onClick={() => onSave({ hidden_dirs: catalog.hidden_dirs.filter((h) => h !== path) })}
                  className="rounded px-1 text-neutral-500 hover:bg-neutral-700 hover:text-neutral-100"
                  title="Wieder einblenden"
                  aria-label={`${path} einblenden`}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Varianten-Ordner">
        <p className="text-xs text-neutral-500">
          Der Duplikat-Scan meldet Bilder in diesen Ordnern (samt Unterordnern) nicht untereinander, nur Kopien anderswo.
          Markieren geht in der Ordneransicht und im Menü „📁 Ordner ▾“ des Katalogs.
        </p>
        {catalog.variant_dirs.length === 0 ? (
          <p className="text-xs text-neutral-500">Keine.</p>
        ) : (
          <ul className="flex flex-wrap gap-1.5 text-xs">
            {catalog.variant_dirs.map((path) => (
              <li key={path} className="flex items-center gap-1 rounded bg-neutral-800 py-0.5 pr-1 pl-2 font-mono">
                {path}
                <button
                  type="button"
                  onClick={() => onSave({ variant_dirs: catalog.variant_dirs.filter((v) => v !== path) })}
                  className="rounded px-1 text-neutral-500 hover:bg-neutral-700 hover:text-neutral-100"
                  title="Bilder darin wieder untereinander vergleichen"
                  aria-label={`${path} als Varianten-Ordner aufheben`}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
