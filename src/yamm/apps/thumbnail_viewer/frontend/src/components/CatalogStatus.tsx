import { MISSING_LIST_URL } from "../api";
import type { CatalogStats, Filters } from "../types";

const fmt = (n: number) => n.toLocaleString("de-DE");

/** Image and tag counts of the catalog; missing and damaged images are a click away. */
export function CatalogCounts({ stats, onFilter }: { stats: CatalogStats; onFilter: (patch: Partial<Filters>) => void }) {
  return (
    <span className="text-sm text-neutral-400">
      {fmt(stats.images)} Bilder · {stats.tags} Tags
      {stats.missing > 0 && (
        <>
          {" · "}
          <button
            type="button"
            onClick={() => onFilter({ missing: "only" })}
            className="text-red-300 hover:text-red-200"
            title="Fehlende Bilder anzeigen"
          >
            {stats.missing === 1 ? "1 Bild fehlt" : `${fmt(stats.missing)} Bilder fehlen`}
          </button>{" "}
          <a
            href={MISSING_LIST_URL}
            target="_blank"
            rel="noreferrer"
            className="text-xs text-neutral-500 hover:text-neutral-300"
            title="Darktable-Pfade der fehlenden Bilder (zum Entfernen in Darktable)"
          >
            (Liste)
          </a>
        </>
      )}
      {stats.damaged > 0 && (
        <>
          {" · "}
          <button
            type="button"
            onClick={() => onFilter({ damaged: true })}
            className="text-amber-300 hover:text-amber-200"
            title="Bilder mit abgeschnittener oder nicht lesbarer Datei anzeigen"
          >
            {fmt(stats.damaged)} beschädigt
          </button>
        </>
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
            <code className="font-mono">{u.path}</code> ({fmt(u.images)} Bilder)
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
