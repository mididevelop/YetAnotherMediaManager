import type { CatalogInfo, CatalogUpdate } from "../../types";
import { Section, Toggle } from "./parts";

/** File protection, copying tags and deleting the catalog. */
export function GeneralTab({
  catalog,
  onSave,
  onTags,
  onDelete,
}: {
  catalog: CatalogInfo;
  onSave: (patch: CatalogUpdate) => void;
  onTags: () => void;
  onDelete: () => void;
}) {
  return (
    <div className="flex flex-col gap-5">
      <div className="grid grid-cols-1 gap-x-6 gap-y-5 md:grid-cols-2">
        <Section title="Dateien">
          <Toggle
            checked={catalog.protect_files}
            onChange={(protect_files) => onSave({ protect_files })}
            label="🔒 Dateischutz"
            hint="Kein XMP-Export und kein Löschen in den Papierkorb (für Kataloge, deren Bilder auch in anderen liegen)"
          />
        </Section>
        <Section title="Tags">
          <p className="text-xs text-neutral-500">Tags aus einem anderen Katalog übernehmen, wahlweise und additiv.</p>
          <div>
            <button
              type="button"
              onClick={onTags}
              className="rounded-lg border border-neutral-700 px-3 py-1 text-xs hover:bg-neutral-800"
            >
              Tags übernehmen …
            </button>
          </div>
        </Section>
      </div>
      {catalog.default || catalog.active ? (
        <p className="text-xs text-neutral-500">
          {catalog.default
            ? "Der Standardkatalog kann nicht gelöscht werden."
            : "Der Katalog ist in Benutzung und kann erst nach einem Wechsel gelöscht werden."}
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-red-900/70 px-3 py-2">
          <div className="min-w-0 flex-1">
            <div className="font-medium">Katalog löschen</div>
            <div className="text-xs text-neutral-500">
              Entfernt die Datenbank <span className="font-mono">{catalog.database}</span> nach einer Sicherung. Die
              Bilddateien bleiben.
            </div>
          </div>
          <button
            type="button"
            onClick={onDelete}
            className="rounded-lg border border-red-900 px-3 py-1 text-xs text-red-300 hover:bg-red-950"
          >
            Löschen …
          </button>
        </div>
      )}
    </div>
  );
}
