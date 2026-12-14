# Diashow

Stand 2026-12-05 (YAMM 0.63.0). Alle Schritte aus Abschnitt 11 sind umgesetzt; feste
Reihenfolgen gibt es seit 2026-12-14 als Alben (`specs/alben.md`). Wunsch: Katalogbilder als
Diashow zeigen, im Vollbild und mit automatischem Weiterblättern. Gedacht ist das zum
Ansehen (auch auf einem zweiten Bildschirm oder einem Fernseher im Browser) und zum
schnellen Aussortieren mit den bekannten Tasten für Sterne, Ablehnen und Farben.

## 1. Ausgangslage

- Die Lightbox (`Lightbox` in `@yamm/ui`, `shared/frontend/src/Lightbox.tsx`) zeigt Bilder,
  Videos und PDFs mit Kopfzeile, Pfeilen und optionalem Seitenbereich. Sie blättert nur
  von Hand (← →) und nur durch die **geladenen** Kacheln der aktuellen Seite
  (`CatalogView`, `LoadMore`). Ein Filter mit 20 000 Treffern lässt sich so nicht am
  Stück ansehen.
- `GET/POST /api/catalog/images/ids` liefert die Ids **aller** Treffer eines Filters in der
  Sortierung des Filters (bis `MAX_IDS = 100 000`). `GET /api/catalog/images/by-id` liefert
  bis zu 1000 Bilder mit allen Feldern.
- `GET /api/catalog/images/{id}/file?display=true` liefert eine darstellbare Kopie (WEBP,
  `DISPLAY_SIZE = 4096`) für PSD und TIFF, nach `specs/raw.md` auch für RAW. Die Kopie
  liegt im Cache und der Browser behält sie 24 h.
- Gespeicherte Filter heißen „Sammlungen“ (`catalog_collections`, `CollectionsPanel`).
  Serien und Themen lassen sich als Filter öffnen.
- Die Tasten 0–5, R und F1–F5 setzen Bewertung, Ablehnen und Farben (`editForKey` in
  `keys.ts`). Die Lightbox des Katalogs nutzt sie bereits.
- Direkt aufrufbare Ansichten gibt es über den Hash, bisher nur `#jobs`.

## 2. Ziel

- **Quelle:** Eine Diashow läuft über den aktuellen Filter (alle Treffer, nicht nur die
  geladenen Kacheln), über die Auswahl, über eine Sammlung oder über eine Serie.
- **Abspielen:** Das Bild steht im Vollbild ohne Bedienelemente und wechselt nach einer
  einstellbaren Zeit. Pause, vor und zurück gehen per Taste, Klick und Wischgeste.
- **Darstellung:** Einstellbar sind Übergang (harter Schnitt oder Überblenden), Einpassen
  (ganzes Bild oder bildfüllend) und eine Einblendung mit Titel, Bewertung und Position.
- **Reihenfolge:** wie im Filter oder gemischt. Ohne Ende läuft die Show im Kreis.
- **Videos** laufen bis zum Ende oder bis zu einer Höchstdauer, auf Wunsch stumm.
  **PDFs** werden übersprungen.
- **Bewerten während der Show:** 0–5, R und F1–F5 wirken auf das gezeigte Bild und
  werden sofort gespeichert. Abgelehnte Bilder fallen auf Wunsch gleich aus der Show.
- **Flüssig:** Das nächste Bild ist geladen und dekodiert, bevor es erscheint. Der
  Bildschirm bleibt an, solange die Show läuft.
- **Ohne Server-Änderung im ersten Schritt:** Die Diashow nutzt nur vorhandene
  Endpunkte. Neu im Backend wären erst gespeicherte Shows (Abschnitt 8).

## 3. Platz im Code

Die Diashow ist eine Ansicht des `thumbnail_viewer`, kein eigenes Backend-Modul, solange
sie nichts speichert:

```
src/yamm/apps/thumbnail_viewer/frontend/src/slideshow/
  Slideshow.tsx        Vollbild-Player: Bühne, Übergang, Einblendung, Tasten
  SlideshowDialog.tsx  Start-Dialog: Quelle, Zeit, Übergang, Reihenfolge, Optionen
  playlist.ts          Ids holen, mischen, Bilder in Blöcken nachladen (rein, testbar)
  timing.ts            Takt, Pause, Videodauer (rein, testbar)
  settings.ts          Einstellungen lesen und schreiben (localStorage, try/catch)
```

Die Lightbox bleibt unverändert. Der Player teilt mit ihr nur `catalogLightboxItem`
(Darstellungs-URL, Poster, Medientyp) und `editForKey`. Ein eigener Player ist
einfacher als eine Lightbox mit Automatik: Er hat keine Kopfzeile und keinen
Seitenbereich und muss zwei Bilder für das Überblenden übereinanderlegen.

## 4. Ablauf

### 4.1 Start

- **Katalogansicht:** Es gibt zwei getrennte Knöpfe:
  - „▶ Diashow“ in der Werkzeugleiste läuft immer über den aktuellen Filter, auch wenn
    Bilder ausgewählt sind.
  - „▶ Diashow“ in der Auswahlleiste (`SelectionBar`, unter „⋯ Mehr“, weil die erste
    Zeile voll ist) läuft nur über die Auswahl. Stapel
    zählen dabei als alle ihre Bilder (`wholeIds`, wie bei den übrigen Aktionen der
    Auswahl).
- **Lightbox:** Die Taste `S` startet die Diashow ab dem gezeigten Bild über dieselbe
  Quelle.
- **Sammlungen und Serien:** Ein ▶ neben dem Namen (`CollectionsPanel`, Tab „Serien“)
  startet über diesen Filter.
- **Shift+Klick** oder **Shift+S** öffnet vorher den Start-Dialog mit den Einstellungen.
  Ein normaler Klick startet sofort mit den zuletzt benutzten Einstellungen.
- **Direktaufruf:** `…/#slideshow?collection=<id>` (optional `&shuffle=1&seconds=8`)
  startet die Show beim Laden der Seite. So kann ein zweites Fenster oder ein
  Fernseher-Browser eine Sammlung zeigen. Mit `Esc` geht es zur normalen Ansicht.

### 4.2 Playlist

1. Ids über `POST /api/catalog/images/ids` mit dem Filter holen. Bei der Auswahl sind es
   deren Ids in der Reihenfolge des Rasters. Abgelehnte Bilder sind **immer**
   ausgeschlossen, auch wenn der Filter oder die Auswahl sie enthält. Beim Filter
   geschieht das schon in der Id-Abfrage: Die Show schickt ihn mit `rejected: false`
   (die Filteroption „abgelehnte mitzeigen“ ist damit aus). Steht der Filter auf „nur
   abgelehnte“ (`rejected_only`), ist der Knopf der Werkzeugleiste gesperrt und erklärt
   das im Tooltip. Bei der Auswahl und beim Nachladen wird anhand von `rejected`
   aussortiert. PDFs und fehlende Dateien (`missing`) werden nach dem Laden der Metadaten
   übersprungen. In der Ähnlichkeitssuche und der Inhaltssuche gibt es keine Id-Abfrage
   für die Rangfolge: Dort läuft die Show über die geladenen Treffer.
2. Mischen ist ein Fisher–Yates über die Id-Liste mit festem Startwert je Show. „Zurück“
   ergibt dann wieder dasselbe Bild.
3. Metadaten werden blockweise über `GET /images/by-id` geholt (100 Ids, nächster Block,
   sobald noch 20 Bilder übrig sind). So passen auch 100 000 Ids in den Speicher, ohne
   alle Bilder zu laden.
4. Fehlt ein Bild beim Nachladen (inzwischen entfernt), wird es übersprungen. Eine leere
   Playlist meldet „Keine Bilder für die Diashow“ und startet nicht.
5. Mehr als `MAX_IDS` Treffer: Der Server antwortet mit 422, die Meldung übernimmt dessen
   Text („Filter einschränken“).

### 4.3 Anzeige

- **Bühne:** schwarzer Hintergrund, Bild per `object-contain` (Einpassen) oder
  `object-cover` (Füllen). Die Quelle ist `catalogDisplayUrl`, also auch PSD, TIFF und RAW
  als Kopie.
- **Vorladen:** Das nächste und das übernächste Bild werden mit `new Image()` und
  `decode()` geladen. Der Wechsel wartet auf `decode()` des nächsten Bildes, höchstens
  aber 10 s. Danach wird übersprungen und im Zähler „1 Bild nicht geladen“ vermerkt.
- **Übergang:** `cut` oder `fade` (CSS-Opacity, 0,2–2 s, Standard 0,6 s). Bei `fade`
  liegen zwei `<img>` übereinander und tauschen die Rollen.
  `prefers-reduced-motion` erzwingt `cut`.
- **Einblendung** (Taste `I` schaltet durch: aus, kurz, ausführlich):
  - *kurz:* Position `12 / 340` und Sterne in einer Ecke, blendet nach 3 s aus;
  - *ausführlich:* zusätzlich Titel, Beschreibung, Datum und Ordner, dauerhaft unten.
- **Bedienleiste:** Sie erscheint bei Mausbewegung und verschwindet nach 2 s wieder: ‹ ▶/❚❚ ›,
  Zeit −/+, Mischen, Vollbild, ✕. Der Mauszeiger wird mit der Leiste ausgeblendet.
- **Vollbild:** Der Start ruft `requestFullscreen()` auf (Option, Standard an). Verlässt
  der Browser das Vollbild, läuft die Show im Fenster weiter.
- **Bildschirm an:** `navigator.wakeLock.request("screen")` beim Start, Freigabe bei
  Pause und Ende. Ist die Funktion nicht verfügbar, passiert nichts.

### 4.4 Takt

- Anzeigedauer 2–60 s, Standard 6 s. Mit `+`/`−` ändert sie sich in Stufen (2, 3, 4, 6, 8,
  10, 15, 20, 30, 60) und wird kurz eingeblendet.
- Der Takt beginnt, wenn das Bild **sichtbar** ist (nach `decode()` und Übergang), nicht
  beim Wechsel. Langsame Bilder verkürzen so nicht die Anzeigezeit.
- Ist der Tab verborgen (`visibilitychange`), pausiert die Show und läuft beim Zurückkehren
  weiter.
- **Videos:** Mit „bis zum Ende“ (Standard) ist der Takt aus und es geht bei `ended`
  weiter. Sonst gilt die Höchstdauer und das Video bricht ab. „Stumm“ ist Standard,
  weil Browser Autoplay mit Ton oft blockieren. Kann der Browser ein Video nicht
  abspielen, wird es übersprungen (kein `PlaybackFallback` in der Show).
- **Ende:** Mit „Endlos“ (Standard) geht es von vorn weiter, gemischt in neuer
  Reihenfolge. Sonst bleibt das letzte Bild stehen und die Leiste zeigt „Ende – ↻ nochmal“.

### 4.5 Tasten

| Taste | Wirkung |
|---|---|
| Leertaste | Pause / weiter |
| → / ← | nächstes / voriges Bild (Takt beginnt neu) |
| Pos1 / Ende | erstes / letztes Bild |
| `+` / `−` | Anzeigedauer länger / kürzer |
| `I` | Einblendung aus / kurz / ausführlich |
| `F` | Vollbild an / aus |
| `M` | Mischen an / aus (ab dem aktuellen Bild) |
| `0`–`5`, `R`, `F1`–`F5` | Bewertung, Ablehnen, Farbe (wie im Raster) |
| `Esc` | Diashow beenden |

Wird ein Bild bewertet, erscheint der neue Wert kurz in der Ecke und der Takt beginnt
neu, damit man die Änderung sieht. Nach `R` geht es sofort weiter und das Bild fällt aus
der Playlist, weil abgelehnte Bilder nie in der Show laufen. Zurücknehmen lässt sich das
nur im Raster, die Einblendung sagt das kurz („Abgelehnt – im Raster rückgängig“). Beim
Beenden lädt die Katalogansicht die geänderten Kacheln neu (`images/by-id`, wie nach dem
Hochskalieren).

Touch: Wischen nach links oder rechts blättert, Tippen schaltet die Leiste ein.

## 5. Einstellungen

Gespeichert im Browser (`localStorage`, Schlüssel `yamm.slideshow.<katalog>`). Fehlt der
Speicher oder schlägt er fehl, gelten die Standardwerte. Die Einstellungen sind eine
Bequemlichkeit je Gerät und bewusst nicht in der Datenbank. Ein Fernseher und ein
Arbeitsplatz wollen oft verschiedene Zeiten.

| Einstellung | Werte | Standard |
|---|---|---|
| Anzeigedauer | 2–60 s | 6 s |
| Übergang | Schnitt, Überblenden | Überblenden |
| Überblenddauer | 0,2–2 s | 0,6 s |
| Einpassen | ganzes Bild, bildfüllend | ganzes Bild |
| Reihenfolge | wie Filter, gemischt | wie Filter |
| Endlos | an/aus | an |
| Einblendung | aus, kurz, ausführlich | kurz |
| Videos | bis zum Ende, Höchstdauer (s), überspringen | bis zum Ende |
| Videos stumm | an/aus | an |
| Vollbild beim Start | an/aus | an |

## 6. Katalogtyp und Dateischutz

Die Diashow gehört zu den Funktionen, die **alle** Katalogtypen haben (`specs/katalogtyp.md`
Abschnitt 3, „Für alle Typen gleich“). Ein neues `Feature` braucht es nicht. Der
Dateischutz betrifft sie nicht, weil die Show keine Dateien ändert. Bewertungen gehen
wie überall nur in die Datenbank.

## 7. Nicht Teil davon

- **Ordneransicht:** Dateien außerhalb des Katalogs bekommen keine Diashow, wie auch
  Bearbeiten und Ähnlichkeitssuche nur für Katalogbilder gelten. Für einen Ordner geht es
  über den Katalogfilter „Ordner“.
- **Musik**, Ken-Burns-Zoom, Bildunterschriften-Layouts und Übergangseffekte jenseits
  des Überblendens.
- **Export als Video** (MP4 aus der Show). Das ist ein eigenes Thema:
  `specs/bildvideo.md`.
- **Fernsteuerung** einer laufenden Show von einem anderen Gerät aus.
- Änderungen an der Lightbox.

## 8. Gespeicherte Diashows (umgesetzt 2026-12-14)

Eine Sammlung kann eigene Show-Einstellungen haben. Eine eigene Tabelle braucht es dafür
nicht:

- `catalog_collections.slideshow jsonb NULL` (Migration) speichert die Einstellungen aus
  Abschnitt 5. Startet die Show über eine Sammlung (▶ oder Adresse), gelten sie vor denen
  des Browsers; gemischt wird nicht, fehlende Werte bekommen den Standard. Werte der
  Adresse gelten weiter vor beiden.
- Der Start-Dialog bietet bei Sammlungen „Einstellungen bei dieser Sammlung speichern“ an.
  Mit Haken bleiben die Einstellungen des Browsers unberührt. Wird der Haken entfernt,
  löscht das die der Sammlung, und die Werte des Dialogs gehen in den Browser.
- Was die Tasten während so einer Show ändern (Zeit, Mischen, Einblendung), gilt nur für
  diese Show: ein Fernseher soll die Sammlung nicht für alle umstellen.
- Server: `PATCH /api/catalog/collections/{id}` mit `slideshow` (Objekt oder `null` zum
  Löschen; fehlt das Feld, bleibt es). Wie beim Filter speichert er das Objekt, wie es
  kommt; die Oberfläche prüft es beim Lesen (`normalizeSettings`). Ersetzt man den Filter
  einer Sammlung, bleiben ihre Einstellungen.
- **Feste Reihenfolgen** (von Hand sortierte Shows) sind Alben: eine zweite Art Sammlung mit
  Bilderliste statt Filter (`specs/alben.md`). Ein Album ohne eigene Einstellungen läuft nie
  gemischt.
- Der Video-Export ist in `specs/bildvideo.md` beschrieben (Entscheidung 2026-12-07):
  kein eigenes Modul `apps/slideshow/`, sondern wie der GIF-Join ein Kern in
  `shared/image_video.py` und ein Router im `thumbnail_viewer`. Die
  Diashow als Video steht dort in Abschnitt 8.

## 9. Entscheidungen (2026-12-04)

1. **Zwei getrennte Knöpfe** für Filter und Auswahl (Abschnitt 4.1).
2. **Abgelehnte Bilder sind immer ausgeschlossen**, unabhängig von Filter und Auswahl.
   Eine Option dafür gibt es nicht (Abschnitte 4.2 und 4.5).
3. **`DISPLAY_SIZE = 4096` reicht.** Gewöhnliche Bilder zeigt die Show im Original, nur
   PSD, TIFF und RAW als Kopie.
4. **`F` schaltet das Vollbild.** Stand 0.63.0 belegen Raster und Lightbox nur 0–5, R,
   F1–F5, ← → und Esc sowie Strg+A/C/V. `S`, `F`, `I` und `M` sind frei, und `F` und
   `F1` unterscheiden sich in `event.key`.

## 10. Tests

- **Rein (`node --test`, Node ≥ 23 liest TypeScript selbst; `npm test`, in der CI vor
  pytest):** `playlist.ts`: Mischen mit Startwert ist
  stabil, Zurück liefert dasselbe Bild, das Nachladen greift ab 20 Restbildern,
  entfernte Bilder werden übersprungen. `timing.ts`: Der Takt beginnt erst nach dem
  Anzeigen, Pause hält ihn an, die Stufen für `+`/`−` stimmen.
- **E2E (`tests/e2e/test_thumbnail_viewer_ui.py`, Playwright):**
  - Start über den Filter mit mehr Treffern als geladenen Kacheln: Die Position zeigt die
    Gesamtzahl, und nach Weiterblättern über die geladenen hinaus kommen weitere Bilder.
  - Start über die Auswahl (Knopf der Auswahlleiste): Nur die ausgewählten Bilder laufen.
    Der Knopf der Werkzeugleiste läuft trotz Auswahl über den ganzen Filter.
  - Ein abgelehntes Bild im Filter und in der Auswahl erscheint in keiner der beiden
    Shows.
  - Leertaste pausiert, → blättert, `Esc` beendet und die Ansicht ist wie vorher.
  - `3` setzt drei Sterne; nach dem Beenden zeigt die Kachel sie.
  - `R`: Das Bild ist weg, die Position zählt neu.
  - `#slideshow?collection=<id>` startet beim Laden.
  - Die Zeiten werden in den Tests mit einer kurzen Anzeigedauer gefahren, ohne `sleep`
    über die Dauer hinaus.

## 11. Umsetzung in Schritten

1. ✓ `playlist.ts`, `timing.ts`, `settings.ts` mit Tests.
2. ✓ `Slideshow.tsx`: Bühne, Vorladen, Schnitt, Takt, Tasten, Vollbild, Wake Lock. Start
   aus der Katalogansicht (Filter und Auswahl, `useSlideshow.tsx`). Videos laufen schon
   stumm bis zum Ende bzw. bis zur Höchstdauer, „überspringen“ nimmt sie aus der Playlist.
3. ✓ Überblenden, Einblendung (`SlideshowInfo.tsx`), Bedienleiste (`SlideshowBar.tsx`,
   oben in der Mitte, damit sie die ausführliche Einblendung unten nicht verdeckt),
   Bewerten mit Überspringen. Ein Klick auf die Bühne zeigt die Leiste wie ein Tippen.
   Steht die Einblendung auf „aus“, erscheint die Ecke beim Bewerten trotzdem kurz mit
   dem neuen Wert. Wird das letzte Bild abgelehnt, endet die Show ohne Meldung.
4. ✓ Start-Dialog (`SlideshowDialog.tsx`), Start aus der Lightbox, aus Sammlungen und
   Serien, Direktaufruf per Hash (`address.ts`). Die Show hängt dafür nicht mehr an der
   Katalogansicht: `SlideshowProvider` in `useSlideshow.tsx` umschließt die App, jede
   Stelle startet sie mit `useSlideshow().start(quelle, optionen)`. Shift+Klick öffnet
   den Dialog bei allen vier Knöpfen. Die Werte der Adresse (`shuffle`, `seconds`) gelten
   nur für diese Show; Fehler beim Start (leere Show, unbekannte Sammlung, zu viele
   Treffer) meldet der Provider unten am Rand. Nach `S` in der Lightbox steht die
   Lightbox nach dem Beenden wieder da. Bewertungen in einer Show aus Sammlung oder
   Serie laden die Katalogansicht neu.
5. ✓ Videos (bis zum Ende, Höchstdauer, stumm, überspringen). Der Takt eines Videos
   beginnt erst, wenn es spielt (`playing`); bis dahin zeigt es sein Vorschaubild, das
   für die nächsten Videos vorab geladen wird. Ein Video, das der Browser ablehnt
   (`error`) oder das nach 10 s noch nicht lädt, fällt aus der Show. Blockiert der
   Browser den Ton, läuft es stumm weiter. Kommt dasselbe Video wieder (Show mit einem
   Video), beginnt es von vorn.
6. ✓ Dokumentation: README (Abschnitt „Slideshow“, `npm test` unter „Tests“), CHANGELOG
   („Unreleased“), Notizbuch-Punkt zum Ausprobieren.
7. ✓ Einstellungen je Sammlung (Abschnitt 8) und „🎞 Video…“ in der Bedienleiste
   (`specs/bildvideo.md` Abschnitt 8).
8. ✓ Feste Reihenfolgen als Alben (`specs/alben.md`).
