interface Props {
  value: number;
  /** When given, the stars are buttons; clicking the active value resets to 0. */
  onChange?: (value: number) => void;
  className?: string;
  /** Tooltip per star (default: the filter wording). */
  title?: (n: number, active: boolean) => string;
}

const filterTitle = (n: number, active: boolean) => (active ? "Filter aufheben" : `mindestens ${n} Sterne`);

export function Stars({ value, onChange, className = "", title = filterTitle }: Props) {
  return (
    <span className={`inline-flex ${className}`} aria-label={`${value} von 5 Sternen`}>
      {[1, 2, 3, 4, 5].map((n) =>
        onChange ? (
          <button
            key={n}
            type="button"
            onClick={() => onChange(n === value ? 0 : n)}
            className={`px-0.5 text-base leading-none ${n <= value ? "text-amber-400" : "text-neutral-600 hover:text-neutral-400"}`}
            title={title(n, n === value)}
          >
            ★
          </button>
        ) : (
          <span key={n} className={n <= value ? "text-amber-400" : "text-neutral-700"}>
            ★
          </span>
        ),
      )}
    </span>
  );
}
