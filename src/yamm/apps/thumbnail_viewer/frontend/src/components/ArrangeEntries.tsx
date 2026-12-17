import { MENU_ENTRY } from "./ActionMenu";

/** What "Ordnen" does with the selected images (selection bar and context menu). */
export interface ArrangeActions {
  /** Put the selected images into an album (opens the choice). */
  onAddToAlbum: () => void;
  /** Make one series of the selection. */
  onMakeSeries: () => void;
  /** Take the selected images out of their series. */
  onLeaveSeries: () => void;
  /** Make the selection one variant group: the duplicate scan no longer pairs them (absent: not offered). */
  onMarkVariants?: () => void;
  /** Take the selected images out of their variant groups. */
  onUnmarkVariants?: () => void;
  /** Join the selected RAW file and JPEG to one pair (absent: the selection is no such two). */
  onJoinPair?: () => void;
}

/** Put the other selected images (and whole stacks) into the series of the first (absent: nothing to join). */
export interface SeriesJoin {
  name: string;
  merged: number;
  onJoin: () => void;
}

interface Props {
  actions: ArrangeActions;
  /** number of selected images */
  count: number;
  /** number of selected images in a series */
  inSeries: number;
  busy: boolean;
  /** also offer joining the series of the selection (the selection bar has its own button) */
  join?: SeriesJoin;
}

/** The entries of the menu "Ordnen": albums, series, variants, RAW pairs. */
export function ArrangeEntries({ actions, count, inSeries, busy, join }: Props) {
  const { onAddToAlbum, onMakeSeries, onLeaveSeries, onMarkVariants, onUnmarkVariants, onJoinPair } = actions;
  return (
    <>
      <button
        type="button"
        data-closes
        disabled={busy}
        onClick={onAddToAlbum}
        title="Die ausgewählten Bilder an ein Album anhängen oder ein neues daraus machen (feste Reihenfolge, z. B. für eine Diashow)"
        className={MENU_ENTRY}
      >
        ▦ Zu Album …
      </button>
      {join && (
        <button
          type="button"
          data-closes
          disabled={busy}
          onClick={join.onJoin}
          title={
            join.merged > 0
              ? `Die Serien und Bilder der Auswahl in die Serie „${join.name}“ zusammenführen; die anderen Serien lösen sich auf`
              : `Die Bilder der Auswahl ans Ende der Serie „${join.name}“ setzen`
          }
          className={MENU_ENTRY}
        >
          {join.merged > 0 ? `▤ Serien zusammenführen (${join.merged + 1})` : `▤ Zur Serie „${join.name}“ hinzufügen`}
        </button>
      )}
      {count > 1 && (
        <button
          type="button"
          data-closes
          disabled={busy || count > 10_000}
          onClick={onMakeSeries}
          title="Die ausgewählten Bilder zu einer Serie zusammenfassen (Stapel mit Titelbild); sie verlassen ihre bisherige Serie"
          className={MENU_ENTRY}
        >
          ▤ Als Serie
        </button>
      )}
      {inSeries > 0 && (
        <button
          type="button"
          data-closes
          disabled={busy}
          onClick={onLeaveSeries}
          title="Die Bilder aus ihrer Serie nehmen; eine Serie mit nur einem Bild wird aufgelöst"
          className={MENU_ENTRY}
        >
          Aus Serie lösen{inSeries > 1 ? ` (${inSeries})` : ""}
        </button>
      )}
      {onMarkVariants && count > 1 && (
        <button
          type="button"
          data-closes
          disabled={busy}
          onClick={onMarkVariants}
          title="Gewollte Varianten: der Duplikat-Scan meldet diese Bilder nicht mehr untereinander (eine Kopie anderswo weiterhin)"
          className={MENU_ENTRY}
        >
          ≠ Varianten
        </button>
      )}
      {onUnmarkVariants && (
        <button
          type="button"
          data-closes
          disabled={busy}
          onClick={onUnmarkVariants}
          title="Die Bilder aus ihrer Variantengruppe nehmen: der Duplikat-Scan vergleicht sie wieder untereinander"
          className={MENU_ENTRY}
        >
          ≠ aufheben
        </button>
      )}
      {onJoinPair && (
        <button
          type="button"
          data-closes
          disabled={busy}
          onClick={onJoinPair}
          title="Die Einträge der RAW-Datei und ihres JPEGs zu einem Paar verbinden"
          className={MENU_ENTRY}
        >
          ⇄ Zu Paar verbinden
        </button>
      )}
    </>
  );
}
