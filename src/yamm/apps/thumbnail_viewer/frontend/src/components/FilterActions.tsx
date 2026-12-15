/** Menu entries of the ⚙ menu (catalog view) for everything the filter matches. */
export function FilterActions({
  series,
  onScanDuplicates,
  onDetectSeries,
}: {
  /** the filter shows one series (its images are compared with each other) */
  series: boolean;
  onScanDuplicates: () => void;
  onDetectSeries: () => void;
}) {
  const entry = "flex w-full flex-col items-start gap-0.5 rounded-md px-3 py-2 text-left hover:bg-neutral-800";
  return (
    <div role="group" aria-label="Aktueller Filter" className="flex flex-col">
      <p className="px-3 pt-1 text-xs text-neutral-500">Aktueller Filter</p>
      <button type="button" role="menuitem" onClick={onScanDuplicates} className={entry}>
        <span className="text-sm text-neutral-100">⧉ Duplikate prüfen</span>
        <span className="text-xs text-neutral-400">
          {series ? "Die Bilder dieser Serie untereinander vergleichen" : "Duplikat-Scan mit dem aktuellen Filter vorbereiten"}
        </span>
      </button>
      {!series && (
        <button type="button" role="menuitem" onClick={onDetectSeries} className={entry}>
          <span className="text-sm text-neutral-100">▤ Serien erkennen</span>
          <span className="text-xs text-neutral-400">Serienbilder und KI-Batches finden und zusammenfassen</span>
        </button>
      )}
    </div>
  );
}
