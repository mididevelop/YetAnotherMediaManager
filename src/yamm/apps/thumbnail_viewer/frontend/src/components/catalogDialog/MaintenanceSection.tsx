import { useState } from "react";
import { dbMaintenanceApi } from "../../api";
import type { CatalogInfo, CatalogUpdate } from "../../types";
import { Section, when } from "./parts";

/** Schedule of the catalog's database maintenance, its last run and starting one now. */
export function MaintenanceSection({ catalog, onSave }: { catalog: CatalogInfo; onSave: (patch: CatalogUpdate) => void }) {
  const [days, setDays] = useState(String(catalog.maintenance_days));
  const [started, setStarted] = useState<string | null>(null);
  const result = catalog.maintenance_result;

  function start() {
    setStarted("startet …");
    dbMaintenanceApi
      .start(catalog.database)
      .then(() => setStarted("läuft (⟳ Jobs)"))
      .catch((e: Error) => setStarted(e.message));
  }

  return (
    <Section title="Datenbank-Wartung">
      <p className="text-xs text-neutral-500">
        Löscht Embeddings entfernter Bilder, räumt die Tabellen auf (VACUUM, ANALYZE) und baut Indizes neu auf. 0 Tage:
        nur von Hand.
      </p>
      <label className="flex flex-wrap items-center gap-1.5" aria-label={`Wartung ${catalog.name}`}>
        alle
        <input
          type="number"
          min={0}
          max={365}
          value={days}
          onChange={(e) => setDays(e.target.value)}
          onBlur={() => {
            const value = Number.parseInt(days, 10);
            if (Number.isInteger(value) && value >= 0 && value <= 365 && value !== catalog.maintenance_days)
              onSave({ maintenance_days: value });
            else setDays(String(catalog.maintenance_days));
          }}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
          className="w-14 rounded border border-neutral-700 bg-neutral-950 px-1 py-0.5 text-neutral-100"
          aria-label="Wartung alle … Tage"
        />
        Tage ab
        <select
          value={catalog.maintenance_hour}
          onChange={(e) => onSave({ maintenance_hour: Number(e.target.value) })}
          disabled={catalog.maintenance_days === 0}
          className="rounded border border-neutral-700 bg-neutral-950 px-1 py-0.5 text-neutral-100 disabled:text-neutral-500"
          aria-label="Wartung ab Uhrzeit"
        >
          {Array.from({ length: 24 }, (_, hour) => (
            <option key={hour} value={hour}>
              {String(hour).padStart(2, "0")}:00
            </option>
          ))}
        </select>
        Uhr
      </label>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs text-neutral-400">
        <dt>zuletzt</dt>
        <dd
          title={
            result
              ? `${result.tables} Tabellen in ${Math.round(result.seconds)} s, ${result.pruned_embeddings} verwaiste Embeddings gelöscht` +
                (result.pruned_removed_files ? `, ${result.pruned_removed_files} Einträge verschwundener Dateien vergessen` : "") +
                (result.reindexed?.length ? `, Index neu aufgebaut: ${result.reindexed.join(", ")}` : "")
              : undefined
          }
        >
          {when(catalog.maintenance_at)}
          {result && result.pruned_embeddings > 0 && ` (${result.pruned_embeddings} Embeddings gelöscht)`}
        </dd>
        <dt>nächste</dt>
        <dd>{catalog.maintenance_next ? `ab ${when(catalog.maintenance_next)}` : "nur von Hand"}</dd>
      </dl>
      <div>
        {started ? (
          <span className="text-xs text-sky-300">{started}</span>
        ) : (
          <button
            type="button"
            onClick={start}
            className="rounded-lg border border-neutral-700 px-3 py-1 text-xs hover:bg-neutral-800"
          >
            Jetzt warten
          </button>
        )}
      </div>
    </Section>
  );
}
