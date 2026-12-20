import { formatCount } from "@yamm/ui";
import { useEffect, useState } from "react";
import { catalogThumbnailUrl, seriesApi } from "../api";
import { describe } from "../filters";
import { SERIES_KINDS } from "../series";
import { loadValue, save } from "../storage";
import type { Filters, SeriesDetection, SeriesDetectOptions } from "../types";

const OPTIONS_KEY = "yamm.thumbnails.seriesDetect";
const DEFAULT_OPTIONS: SeriesDetectOptions = {
  cameraGap: 2,
  aiGap: 300,
  checkAiGap: true,
  checkLook: true,
  maxDistance: 0.1,
  minImages: 3,
};
/** fewest images a detected series may have */
const MIN_IMAGES = 2;
/** thumbnails shown per proposal */
const PREVIEW = 8;

interface Props {
  /** the images to look at (those already in a series are skipped) */
  filters: Filters;
  onClose: () => void;
  /** series were created: the catalog has to reload */
  onApplied: () => void;
}

const inputClass = "w-20 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs outline-none focus:border-sky-500";

/** Finds series among the filtered images and creates the chosen ones. */
export function SeriesDetectDialog({ filters, onClose, onApplied }: Props) {
  const [options, setOptions] = useState<SeriesDetectOptions>(() => ({
    ...DEFAULT_OPTIONS,
    ...loadValue<Partial<SeriesDetectOptions>>(OPTIONS_KEY, {}),
  }));
  const [found, setFound] = useState<SeriesDetection | null>(null);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<number | null>(null);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  function change(patch: Partial<SeriesDetectOptions>) {
    const next = { ...options, ...patch };
    setOptions(next);
    save(OPTIONS_KEY, next);
  }

  async function detect() {
    setBusy(true);
    setError(null);
    setCreated(null);
    try {
      const result = await seriesApi.detect(filters, options);
      setFound(result);
      setChosen(new Set(result.proposals.map((_, i) => i)));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!found) return;
    setBusy(true);
    setError(null);
    try {
      const result = await seriesApi.apply(found.proposals.filter((_, i) => chosen.has(i)));
      setCreated(result.count);
      setFound(null);
      onApplied();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function toggle(index: number) {
    setChosen((current) => {
      const next = new Set(current);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
  }

  const images = found ? found.proposals.filter((_, i) => chosen.has(i)).reduce((n, p) => n + p.image_ids.length, 0) : 0;

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Serien erkennen"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-5xl flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <div className="flex items-center gap-3">
          <h2 className="text-base font-semibold">Serien erkennen</h2>
          <button type="button" onClick={onClose} className="ml-auto text-neutral-400 hover:text-neutral-100" aria-label="Schließen">
            ✕
          </button>
        </div>
        <p className="text-xs text-neutral-400">
          Sucht unter den Bildern des Filters <span className="text-neutral-200">{describe(filters)}</span>, die noch in keiner
          Serie sind: Serienbilder (gleiche Kamera und Ordner, kurz nacheinander), KI-Batches (gleicher Prompt, mehrere
          Seeds) und KI-Variationen (gleicher Seed, geänderter Prompt). Erst die gewählten Vorschläge werden angelegt.
        </p>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-neutral-300">
          <label className="flex items-center gap-1.5">
            Kamera: höchstens
            <input
              type="number"
              min={0.1}
              max={3600}
              step={0.5}
              value={options.cameraGap}
              onChange={(e) => change({ cameraGap: Number(e.target.value) || DEFAULT_OPTIONS.cameraGap })}
              className={inputClass}
              aria-label="Sekunden zwischen zwei Aufnahmen"
            />
            s Abstand
          </label>
          <label className="flex items-center gap-1.5" title="Aus: KI-Bilder bilden eine Serie, egal wie weit sie zeitlich auseinanderliegen">
            <input
              type="checkbox"
              checked={options.checkAiGap}
              onChange={(e) => change({ checkAiGap: e.target.checked })}
              className="accent-sky-500"
              aria-label="KI-Zeitfenster"
            />
            KI: höchstens
            <input
              type="number"
              min={0.1}
              max={1440}
              step={1}
              disabled={!options.checkAiGap}
              value={options.aiGap / 60}
              onChange={(e) => change({ aiGap: (Number(e.target.value) || DEFAULT_OPTIONS.aiGap / 60) * 60 })}
              className={`${inputClass} disabled:opacity-50`}
              aria-label="Minuten zwischen zwei generierten Bildern"
            />
            min Abstand
          </label>
          <label className="flex items-center gap-1.5">
            ab
            <input
              type="number"
              min={MIN_IMAGES}
              max={10000}
              step={1}
              value={options.minImages}
              onChange={(e) => change({ minImages: Math.max(MIN_IMAGES, Math.round(Number(e.target.value)) || MIN_IMAGES) })}
              className={inputClass}
              aria-label="Mindestanzahl Bilder einer Serie"
            />
            Bildern
          </label>
          <label className="flex items-center gap-1.5" title="Gespeicherte Bildanalysen (Duplikate) trennen eine Serie, wo sich das Motiv ändert; Bilder ohne Kamera und Prompt brauchen sie">
            <input
              type="checkbox"
              checked={options.checkLook}
              onChange={(e) => change({ checkLook: e.target.checked })}
              className="accent-sky-500"
            />
            Bildinhalt vergleichen, Ähnlichkeit ab
            <input
              type="number"
              min={50}
              max={99}
              step={1}
              disabled={!options.checkLook}
              value={Math.round((1 - options.maxDistance) * 100)}
              onChange={(e) => change({ maxDistance: 1 - (Number(e.target.value) || 90) / 100 })}
              className={`${inputClass} disabled:opacity-50`}
              aria-label="Mindest-Ähnlichkeit in Prozent"
            />
            %
          </label>
          <button
            type="button"
            disabled={busy}
            onClick={() => void detect()}
            className="ml-auto rounded-md bg-sky-700 px-3 py-1.5 font-medium text-white hover:bg-sky-600 disabled:opacity-50"
          >
            {busy && !found ? "sucht …" : "Suchen"}
          </button>
        </div>
        {error && <p className="text-red-300">{error}</p>}
        {created !== null && (
          <p className="text-emerald-300" role="status">
            {created} Serie{created === 1 ? "" : "n"} angelegt.
          </p>
        )}
        {found && (
          <>
            <div className="flex flex-wrap items-center gap-3 text-xs text-neutral-400">
              <span>
                {formatCount(found.total)} Vorschläge aus {formatCount(found.images)} Bildern
                {found.total > found.proposals.length && ` (die ersten ${found.proposals.length})`}
              </span>
              {found.proposals.length > 0 && (
                <>
                  <button type="button" onClick={() => setChosen(new Set(found.proposals.map((_, i) => i)))} className="text-sky-400 hover:text-sky-300">
                    alle
                  </button>
                  <button type="button" onClick={() => setChosen(new Set())} className="text-sky-400 hover:text-sky-300">
                    keine
                  </button>
                </>
              )}
            </div>
            <ul className="flex min-h-0 flex-col divide-y divide-neutral-800 overflow-y-auto" aria-label="Vorschläge">
              {found.proposals.map((proposal, i) => (
                <li key={proposal.image_ids[0]} className="flex items-center gap-3 py-2">
                  <input
                    type="checkbox"
                    checked={chosen.has(i)}
                    onChange={() => toggle(i)}
                    className="size-4 shrink-0 accent-sky-500"
                    aria-label={`${proposal.name} anlegen`}
                  />
                  <span className="w-48 shrink-0">
                    <span className="block truncate text-neutral-100" title={proposal.name}>
                      {proposal.name}
                    </span>
                    <span className="text-xs text-neutral-500">
                      {SERIES_KINDS[proposal.kind]} · {proposal.image_ids.length} Bilder
                    </span>
                  </span>
                  <span className="flex min-w-0 gap-1 overflow-hidden">
                    {proposal.image_ids.slice(0, PREVIEW).map((id) => (
                      <img
                        key={id}
                        src={catalogThumbnailUrl(id)}
                        alt=""
                        loading="lazy"
                        className={`size-14 shrink-0 rounded bg-neutral-800 object-cover ${id === proposal.cover_id ? "ring-2 ring-teal-500" : ""}`}
                      />
                    ))}
                    {proposal.image_ids.length > PREVIEW && (
                      <span className="self-center px-1 text-xs text-neutral-500">+{proposal.image_ids.length - PREVIEW}</span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
            {found.proposals.length === 0 && <p className="py-6 text-center text-neutral-500">Keine Serien gefunden.</p>}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={onClose} className="rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800">
                Abbrechen
              </button>
              <button
                type="button"
                disabled={busy || chosen.size === 0}
                onClick={() => void apply()}
                className="rounded-md bg-teal-700 px-3 py-1.5 font-medium text-white hover:bg-teal-600 disabled:opacity-50"
              >
                {chosen.size} Serie{chosen.size === 1 ? "" : "n"} anlegen ({images} Bilder)
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
