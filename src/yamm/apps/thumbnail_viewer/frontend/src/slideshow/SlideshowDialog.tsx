import { formatCount } from "@yamm/ui";
import { useEffect, useState, type ReactNode } from "react";
import { DEFAULT_SETTINGS, MAX_VIDEO_SECONDS, normalizeSettings, type SlideshowSettings } from "./settings.ts";
import { STEPS } from "./timing.ts";

interface Props {
  /** What the show runs over ("alle Bilder des Filters", "Sammlung „Strände“", …). */
  source: string;
  settings: SlideshowSettings;
  /** The show runs over a collection: offer to keep the settings with it (`true`: it has some). */
  ownSettings?: boolean;
  /** `own`: keep the settings with the collection instead of this browser. */
  onStart: (settings: SlideshowSettings, own: boolean) => void;
  onClose: () => void;
}

/** Lengths of the cross-fade offered, in seconds. */
const FADES = [0.2, 0.4, 0.6, 0.8, 1, 1.5, 2];

const FIELD = "rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-sm text-neutral-100";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="grid grid-cols-[9rem_1fr] items-center gap-3">
      <span className="text-neutral-400">{label}</span>
      <span className="flex items-center gap-2">{children}</span>
    </label>
  );
}

function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <label className="flex items-center gap-2">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="accent-sky-500" />
      {label}
    </label>
  );
}

/**
 * The settings of a slideshow before it starts (Shift+click or Shift+S, `specs/diashow.md`
 * 4.1 and 5). They are remembered for the next show of this catalog in this browser, or
 * with the collection the show runs over (8).
 */
export function SlideshowDialog({ source, settings, ownSettings, onStart, onClose }: Props) {
  const [s, setS] = useState(settings);
  const [own, setOwn] = useState(ownSettings ?? false);
  // checked when the show starts: a number field may be half typed meanwhile
  const change = (patch: Partial<SlideshowSettings>) => setS((current) => ({ ...current, ...patch }));

  useEffect(() => {
    // modal: the keys stay in the dialog (not the grid or lightbox behind it)
    function onKey(event: KeyboardEvent) {
      event.stopPropagation();
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/70 p-4 text-neutral-100"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Diashow starten"
    >
      <form
        onClick={(e) => e.stopPropagation()}
        onSubmit={(e) => {
          e.preventDefault();
          onStart(normalizeSettings(s), own);
        }}
        className="flex w-full max-w-md flex-col gap-3 rounded-xl border border-neutral-700 bg-neutral-900 p-5 text-sm shadow-2xl"
      >
        <h2 className="text-base font-semibold">▶ Diashow</h2>
        <p className="text-neutral-400">
          Über <span className="text-neutral-100">{source}</span> – ohne abgelehnte Bilder und PDFs.
        </p>
        <Row label="Anzeigedauer">
          <select value={s.seconds} onChange={(e) => change({ seconds: Number(e.target.value) })} className={FIELD}>
            {STEPS.map((n) => (
              <option key={n} value={n}>
                {n} s
              </option>
            ))}
          </select>
        </Row>
        <Row label="Übergang">
          <select
            value={s.transition}
            onChange={(e) => change({ transition: e.target.value as SlideshowSettings["transition"] })}
            className={FIELD}
          >
            <option value="fade">Überblenden</option>
            <option value="cut">harter Schnitt</option>
          </select>
          {s.transition === "fade" && (
            <select
              value={s.fadeSeconds}
              onChange={(e) => change({ fadeSeconds: Number(e.target.value) })}
              aria-label="Überblenddauer"
              className={FIELD}
            >
              {FADES.includes(s.fadeSeconds) ? null : <option value={s.fadeSeconds}>{s.fadeSeconds} s</option>}
              {FADES.map((n) => (
                <option key={n} value={n}>
                  {formatCount(n)} s
                </option>
              ))}
            </select>
          )}
        </Row>
        <Row label="Einpassen">
          <select value={s.fit} onChange={(e) => change({ fit: e.target.value as SlideshowSettings["fit"] })} className={FIELD}>
            <option value="contain">ganzes Bild</option>
            <option value="cover">bildfüllend</option>
          </select>
        </Row>
        <Row label="Reihenfolge">
          <select
            value={s.shuffle ? "mixed" : "filter"}
            onChange={(e) => change({ shuffle: e.target.value === "mixed" })}
            className={FIELD}
          >
            <option value="filter">wie im Filter</option>
            <option value="mixed">gemischt</option>
          </select>
        </Row>
        <Row label="Einblendung">
          <select
            value={s.overlay}
            onChange={(e) => change({ overlay: e.target.value as SlideshowSettings["overlay"] })}
            className={FIELD}
          >
            <option value="off">aus</option>
            <option value="short">kurz (Position, Sterne)</option>
            <option value="full">ausführlich (mit Titel und Text)</option>
          </select>
        </Row>
        <Row label="Videos">
          <select value={s.video} onChange={(e) => change({ video: e.target.value as SlideshowSettings["video"] })} className={FIELD}>
            <option value="end">bis zum Ende</option>
            <option value="max">höchstens …</option>
            <option value="skip">überspringen</option>
          </select>
          {s.video === "max" && (
            <>
              <input
                type="number"
                min={2}
                max={MAX_VIDEO_SECONDS}
                value={s.videoMaxSeconds}
                onChange={(e) => change({ videoMaxSeconds: Number(e.target.value) })}
                aria-label="Höchstdauer eines Videos in Sekunden"
                className={`${FIELD} w-20`}
              />
              <span className="text-neutral-500">s</span>
            </>
          )}
        </Row>
        <div className="flex flex-wrap gap-x-5 gap-y-2 pt-1">
          <Check label="Endlos" checked={s.loop} onChange={(loop) => change({ loop })} />
          <Check label="Videos stumm" checked={s.muted} onChange={(muted) => change({ muted })} />
          <Check label="Vollbild beim Start" checked={s.fullscreen} onChange={(fullscreen) => change({ fullscreen })} />
        </div>
        {ownSettings !== undefined && (
          <div
            className="border-t border-neutral-800 pt-3"
            title="Die Einstellungen gelten dann in jedem Browser, wenn diese Sammlung als Diashow läuft. Ohne Haken gelten die Einstellungen dieses Browsers."
          >
            <Check label="Einstellungen bei dieser Sammlung speichern" checked={own} onChange={setOwn} />
          </div>
        )}
        <div className="flex items-center gap-2 pt-2">
          <button
            type="button"
            onClick={() => setS({ ...DEFAULT_SETTINGS })}
            className="rounded-md px-2 py-1 text-xs text-neutral-400 hover:text-neutral-200"
          >
            Standard
          </button>
          <button
            type="button"
            onClick={onClose}
            className="ml-auto rounded-md border border-neutral-700 px-3 py-1.5 hover:bg-neutral-800"
          >
            Abbrechen
          </button>
          <button type="submit" autoFocus className="rounded-md bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500">
            ▶ Starten
          </button>
        </div>
      </form>
    </div>
  );
}
