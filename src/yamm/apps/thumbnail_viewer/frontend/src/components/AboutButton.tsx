import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { versionApi } from "../api";
import type { About } from "../types";

/** A Hugging Face commit is shown shortened, a file name as it is. */
const shortRevision = (revision: string) => (/^[0-9a-f]{40}$/.test(revision) ? revision.slice(0, 12) : revision);

function Row({ label, value, title }: { label: string; value: string; title?: string }) {
  return (
    <div className="flex gap-3 py-1">
      <dt className="w-32 shrink-0 text-neutral-500">{label}</dt>
      <dd className="min-w-0 break-words text-neutral-100" title={title}>
        {value}
      </dd>
    </div>
  );
}

function AboutDialog({ about, onClose }: { about: About; onClose: () => void }) {
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const db = about.database;
  const heading = "mb-1 text-xs font-semibold tracking-wide text-neutral-400 uppercase";
  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Über YAMM"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-full w-full max-w-2xl flex-col gap-4 overflow-y-auto rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <div className="flex items-baseline gap-3">
          <h2 className="text-base font-semibold">Über YAMM</h2>
          <span className="text-neutral-400">YetAnotherMediaManager {about.version}</span>
        </div>
        <section aria-label="Programm">
          <h3 className={heading}>Programm</h3>
          <dl>
            <Row label="YAMM" value={about.version} />
            <Row label="Python" value={about.python} title={about.executable} />
            <Row label="System" value={about.platform} />
          </dl>
        </section>
        <section aria-label="Datenbank">
          <h3 className={heading}>Datenbank</h3>
          <dl>
            <Row label="PostgreSQL" value={db.server ?? "unbekannt"} />
            <Row label="pgvector" value={db.pgvector ?? "nicht installiert"} />
            <Row label="Katalog" value={`${db.catalog} (${db.database})`} />
            <Row label="Schema" value={db.schema_revision ?? "unbekannt"} title="Alembic-Revision" />
          </dl>
        </section>
        <section aria-label="KI-Modelle">
          <h3 className={heading}>KI-Modelle</h3>
          <ul className="flex flex-col divide-y divide-neutral-800">
            {about.models.map((m) => (
              <li key={m.key} className="py-2">
                <div className="text-neutral-100">{m.purpose}</div>
                <div className="font-mono text-xs break-all text-sky-200">{m.model}</div>
                <div className="text-xs text-neutral-400">
                  {m.revision ? (
                    <span title={m.revision}>Version {shortRevision(m.revision)} · </span>
                  ) : (
                    m.extra && <span className="text-amber-300/90">noch nicht heruntergeladen · </span>
                  )}
                  {m.details}
                  {!m.installed && m.extra && (
                    <span className="text-amber-300/90"> · Extra „{m.extra}“ nicht installiert</span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
        <section aria-label="Bibliotheken">
          <h3 className={heading}>Bibliotheken</h3>
          <dl className="grid grid-cols-1 gap-x-6 sm:grid-cols-2">
            {about.libraries.map((lib) => (
              <div key={lib.name} className="flex justify-between gap-3 border-b border-neutral-800/60 py-0.5">
                <dt className="text-neutral-400">{lib.name}</dt>
                <dd className={`font-mono text-xs ${lib.version ? "text-neutral-100" : "text-neutral-600"}`}>
                  {lib.version ?? "–"}
                </dd>
              </div>
            ))}
          </dl>
        </section>
        <div className="flex justify-end">
          <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
            Schließen
          </button>
        </div>
      </div>
    </div>
  );
}

/** "ⓘ" next to the version: opens "Über YAMM" with the versions of everything in use. */
export function AboutButton() {
  const [about, setAbout] = useState<About | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  function open() {
    setLoading(true);
    setError(null);
    versionApi
      .about()
      .then(setAbout)
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }

  return (
    <>
      <button
        type="button"
        onClick={open}
        disabled={loading}
        aria-label="Über YAMM"
        title={error ? `Über YAMM: ${error}` : "Über YAMM: Versionen, KI-Modelle, Bibliotheken"}
        className={`rounded-full px-1 text-sm leading-none hover:text-neutral-100 ${error ? "text-red-300" : "text-neutral-500"}`}
      >
        ⓘ
      </button>
      {about && createPortal(<AboutDialog about={about} onClose={() => setAbout(null)} />, document.body)}
    </>
  );
}
