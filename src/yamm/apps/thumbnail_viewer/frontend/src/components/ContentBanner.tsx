interface Props {
  query: string;
  /** Images found (at most the search's limit). */
  found: number;
  /** Catalog images analysed for the search by content. */
  analysed: number;
  /** The catalog's image count, if known. */
  images: number | null;
  /** An analysis is queued or running. */
  analysing: boolean;
}

/** Head of the search by content: what was searched and how much of the catalog it covers. */
export function ContentBanner({ query, found, analysed, images, analysing }: Props) {
  const share = images !== null && analysed < images;
  return (
    <div
      className="mb-4 rounded-lg border border-violet-900 bg-violet-950/30 p-3 text-sm text-neutral-200"
      role="status"
    >
      Inhalt „<strong>{query}</strong>“: die {found.toLocaleString("de-DE")} passendsten Bilder zuerst; die übrigen
      Filter gelten.
      {analysed === 0 ? (
        <span className="block text-amber-300">
          Noch kein Bild ist für die Inhaltssuche analysiert – neue Bilder werden nach dem Import im Hintergrund
          analysiert, den ganzen Katalog analysiert <code>yamm-analyse --clip-only</code>.
        </span>
      ) : (
        (share || analysing) && (
          <span className="block text-neutral-400">
            {analysed.toLocaleString("de-DE")}
            {share && ` von ${images!.toLocaleString("de-DE")}`} Bildern analysiert
            {analysing ? " – die Analyse läuft, weitere Bilder folgen." : "; nur analysierte Bilder werden gefunden."}
          </span>
        )
      )}
    </div>
  );
}
