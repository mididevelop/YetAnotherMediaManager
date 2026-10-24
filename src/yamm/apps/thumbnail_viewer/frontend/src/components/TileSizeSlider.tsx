/** Size of the grid tiles in pixels. */
export function TileSizeSlider({ value, onChange }: { value: number; onChange: (size: number) => void }) {
  return (
    <label className="hidden items-center gap-2 text-sm text-neutral-400 sm:flex" title="Kachelgröße">
      <span className="hidden 2xl:inline">Größe</span>
      <input
        type="range"
        min={120}
        max={400}
        step={20}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-20 accent-sky-500 2xl:w-28"
        aria-label="Kachelgröße"
      />
    </label>
  );
}
