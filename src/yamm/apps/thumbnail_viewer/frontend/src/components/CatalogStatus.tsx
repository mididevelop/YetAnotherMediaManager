import { formatCount } from "@yamm/ui";
import { useState } from "react";
import { catalogApi, MISSING_LIST_URL } from "../api";
import type { CatalogStats, Filters } from "../types";
import { confirmDialog } from "./Dialogs";


interface CountsProps {
  stats: CatalogStats;
  onFilter: (patch: Partial<Filters>) => void;
  /** Missing images were removed from the catalog: counts and images changed. */
  onRemoved: () => void;
}

/** Ask, then remove every missing image from the catalog; resolves the message to show. */
async function removeMissing(stats: CatalogStats): Promise<string | null> {
  const unreachable = stats.unreachable.reduce((sum, u) => sum + u.images, 0);
  const ok = await confirmDialog(
    `${formatCount(stats.missing)} fehlende Bilder aus dem Katalog entfernen?\n\n` +
      "Ihre Bewertungen, Tags und Texte gehen verloren; Dateien werden nicht angefasst." +
      (unreachable > 0
        ? `\n\nAchtung: ${formatCount(unreachable)} davon liegen in nicht erreichbaren Ordnern ` +
          `(${stats.unreachable.map((u) => u.path).join(", ")}) – ist dort nur das Laufwerk nicht verbunden, ` +
          "sind die Dateien vermutlich in Ordnung."
        : ""),
    { title: "Fehlende Bilder entfernen", confirmLabel: "Entfernen" },
  );
  if (!ok) return null;
  const { removed } = await catalogApi.removeMissing();
  return `${formatCount(removed)} fehlende Bilder aus dem Katalog entfernt.`;
}

/**
 * Problems of the catalog in the header: missing and damaged images, a click away.
 * The numbers of images and tags stand above the grid and over the tag tree.
 */
export function CatalogCounts({ stats, onFilter, onRemoved }: CountsProps) {
  const [message, setMessage] = useState<string | null>(null);

  function remove() {
    removeMissing(stats)
      .then((done) => {
        if (done === null) return;
        setMessage(done);
        onRemoved();
      })
      .catch((e: Error) => setMessage(e.message));
  }

  if (stats.missing === 0 && stats.damaged === 0 && !message) return null;
  return (
    <span className="flex flex-wrap items-baseline gap-x-3 text-sm text-neutral-400">
      {stats.missing > 0 && (
        <span>
          <button
            type="button"
            onClick={() => onFilter({ missing: "only" })}
            className="text-red-300 hover:text-red-200"
            title="Fehlende Bilder anzeigen"
          >
            {stats.missing === 1 ? "1 Bild fehlt" : `${formatCount(stats.missing)} Bilder fehlen`}
          </button>{" "}
          <a
            href={MISSING_LIST_URL}
            target="_blank"
            rel="noreferrer"
            className="text-xs text-neutral-500 hover:text-neutral-300"
            title="Darktable-Pfade der fehlenden Bilder (zum Entfernen in Darktable)"
          >
            (Liste)
          </a>{" "}
          <button
            type="button"
            onClick={remove}
            className="text-xs text-neutral-500 hover:text-red-300"
            title="Alle fehlenden Bilder aus dem Katalog entfernen (Dateien bleiben unberührt)"
          >
            (entfernen …)
          </button>
        </span>
      )}
      {message && (
        <span role="status" className="text-xs text-neutral-400">
          {message}
        </span>
      )}
      {stats.damaged > 0 && (
        <button
          type="button"
          onClick={() => onFilter({ damaged: true })}
          className="text-amber-300 hover:text-amber-200"
          title="Bilder mit abgeschnittener oder nicht lesbarer Datei anzeigen"
        >
          {formatCount(stats.damaged)} beschädigt
        </button>
      )}
    </span>
  );
}

/** Folders of catalog images that cannot be reached, and how to make them reachable. */
export function UnreachableNotice({ stats }: { stats: CatalogStats }) {
  const { unreachable } = stats;
  if (unreachable.length === 0) return null;
  return (
    <div role="alert" className="rounded-lg border border-amber-800 bg-amber-950/40 px-4 py-2 text-sm text-amber-100">
      <p>
        ⚠ {unreachable.length === 1 ? "Ein Ordner ist" : `${unreachable.length} Ordner sind`} nicht erreichbar – die
        Bilder darin gelten als fehlend, die Dateien sind vermutlich in Ordnung:
      </p>
      <ul className="my-1 ml-5 list-disc">
        {unreachable.map((u) => (
          <li key={u.path}>
            <code className="font-mono">{u.path}</code> ({formatCount(u.images)} Bilder)
          </li>
        ))}
      </ul>
      <p className="text-xs text-amber-200/80">
        {stats.in_container ? (
          <>
            YAMM läuft im Container: den Ordner in <code>docker-compose.override.yml</code> unter <code>volumes</code> mit
            demselben Pfad eintragen (z. B.{" "}
            <code>
              - {unreachable[0].path}:{unreachable[0].path}
            </code>
            ), dann <code>docker compose --profile app up -d</code> und „Prüfen &amp; Vorschaubilder“.
          </>
        ) : (
          <>Ist das Laufwerk verbunden? Danach „Prüfen &amp; Vorschaubilder“ ausführen.</>
        )}
      </p>
    </div>
  );
}
