interface Props {
  visible: boolean;
  paused: boolean;
  /** The last image of a show without loop is shown. */
  ended: boolean;
  seconds: number;
  mixed: boolean;
  fullscreen: boolean;
  onPrevious: () => void;
  onNext: () => void;
  onPause: () => void;
  onAgain: () => void;
  onSeconds: (direction: 1 | -1) => void;
  onMix: () => void;
  onFullscreen: () => void;
  /** End the show and make a video of it (absent: not offered). */
  onVideo?: () => void;
  onClose: () => void;
  /** The mouse is over the bar: it stays. */
  onHover: (over: boolean) => void;
}

const BUTTON =
  "rounded-md px-2.5 py-1 text-white/80 hover:bg-white/15 hover:text-white disabled:opacity-40 aria-pressed:bg-white/20 aria-pressed:text-white";

/** The controls of the slideshow; they appear when the mouse moves (`specs/diashow.md` 4.3). */
export function SlideshowBar(props: Props) {
  const { visible, paused, ended, seconds, mixed, fullscreen } = props;
  return (
    <div
      role="toolbar"
      aria-label="Diashow-Steuerung"
      aria-hidden={!visible}
      inert={!visible}
      onMouseEnter={() => props.onHover(true)}
      onMouseLeave={() => props.onHover(false)}
      onClick={(e) => e.stopPropagation()}
      onTouchStart={(e) => e.stopPropagation()}
      onTouchEnd={(e) => e.stopPropagation()}
      className={`absolute top-4 left-1/2 flex -translate-x-1/2 items-center gap-1 rounded-lg bg-black/70 px-2 py-1.5 text-sm shadow-lg backdrop-blur transition-opacity duration-300 ${
        visible ? "opacity-100" : "pointer-events-none opacity-0"
      }`}
    >
      <button type="button" onClick={props.onPrevious} className={BUTTON} title="Voriges Bild (←)" aria-label="Voriges Bild">
        ‹
      </button>
      {ended ? (
        <button type="button" onClick={props.onAgain} className={BUTTON} title="Von vorn (Leertaste)">
          Ende – ↻ nochmal
        </button>
      ) : (
        <button
          type="button"
          onClick={props.onPause}
          className={BUTTON}
          title={paused ? "Weiter (Leertaste)" : "Pause (Leertaste)"}
          aria-label={paused ? "Weiter" : "Pause"}
        >
          {paused ? "▶" : "❚❚"}
        </button>
      )}
      <button type="button" onClick={props.onNext} className={BUTTON} title="Nächstes Bild (→)" aria-label="Nächstes Bild">
        ›
      </button>
      <span className="mx-1 h-5 w-px bg-white/20" />
      <button type="button" onClick={() => props.onSeconds(-1)} className={BUTTON} title="Kürzer anzeigen (−)" aria-label="Kürzer">
        −
      </button>
      <span className="w-10 text-center tabular-nums text-white/80" aria-label="Anzeigedauer">
        {seconds} s
      </span>
      <button type="button" onClick={() => props.onSeconds(1)} className={BUTTON} title="Länger anzeigen (+)" aria-label="Länger">
        +
      </button>
      <span className="mx-1 h-5 w-px bg-white/20" />
      <button type="button" onClick={props.onMix} aria-pressed={mixed} className={BUTTON} title="Gemischt ab diesem Bild (M)">
        ⤨ Mischen
      </button>
      <button
        type="button"
        onClick={props.onFullscreen}
        aria-pressed={fullscreen}
        className={BUTTON}
        title="Vollbild an/aus (F)"
      >
        ⛶ Vollbild
      </button>
      {props.onVideo && (
        <button
          type="button"
          onClick={props.onVideo}
          className={BUTTON}
          title="Diashow beenden und als Video (MP4) speichern: diese Bilder in dieser Reihenfolge, mit diesen Einstellungen"
        >
          🎞 Video…
        </button>
      )}
      <button type="button" onClick={props.onClose} className={BUTTON} title="Diashow beenden (Esc)" aria-label="Diashow beenden">
        ✕
      </button>
    </div>
  );
}
