# Artist-Feld in der Filterleiste

Stand 2026-12-17 (nach YAMM 0.93.0), umgesetzt. Wunsch: Im Katalog direkt nach einem Artist
filtern, ohne im Tag-Baum zu klappen oder den Umweg über den Tab „Artists“
(`specs/artists.md`) zu nehmen.

## 1. Ausgangslage

Gemessen am 2026-12-17, nur lesend:

- **computer graphics** (`digital_art`): 99 Artists (Tags direkt unter `artist`) mit
  zusammen 35.308 Bildern. Nur **3 Bilder** tragen mehr als einen Artist. Später werden es
  rund 800 Artists.
- **real stuff** (`digital_art`) und **Standard** (`mixed`): noch kein Tag `artist`.

Heute gibt es zwei Wege, nach einem Artist zu filtern:
- Im Tag-Baum den Tag `artist|<Name>` anhaken. Seit 0.93.0 steht er in einer
  Buchstabengruppe (`specs/baum-gruppen.md`).
- Im Tab „Artists“ eine Karte anklicken. Das setzt den Filter zurück und wählt die Tags mit
  ODER.

Beide Wege laufen über `Filters.tags`. Dort gilt eine einzige Verknüpfung für alle Tags,
`match` mit UND oder ODER:

- Mit **UND** finden zwei Artists fast nichts. Nur 3 Bilder haben zwei Artists.
- Mit **ODER** verliert jeder andere Tag seine Wirkung. „Ann ODER Bob ODER Strand“ zeigt
  alle Bilder von Ann, auch die ohne Strand.

„Bilder von Ann oder Bob, jeweils am Strand“ lässt sich heute nicht ausdrücken.

## 2. Ziel

Ein Feld **„Artist …“** in der Filterleiste mit Autovervollständigung. Die gewählten
Artists stehen in einem **eigenen Filterfeld** `artists`:

- Artists untereinander sind immer mit **ODER** verknüpft.
- Zum Rest des Filters, also auch zu den Tags, gilt **UND**.
- Unter-Tags eines Artists zählen immer mit, unabhängig von „+Unter“, wie im Tab „Artists“.

„Ann, Bob“ im Artist-Feld plus „Strand“ als Tag mit UND ergibt die Bilder von Ann oder Bob,
die den Tag Strand tragen.

Nichts Neues in der Datenbank, keine Migration. Gespeicherte Filter und Sammlungen bekommen
das Feld dazu, ältere ohne Feld gelten als leer.

## 3. Filterfeld

| Ort | Name | Bedeutung |
|---|---|---|
| Frontend `Filters` | `artists: string[]` | Tag-Pfade `artist|<Name>`, Standard `[]` |
| GET-Parameter | `artist` (mehrfach) | wie `tags` |
| `FilterIn` (POST) | `artists: list[str] = []` | Exporte, Duplikat-Scan, Diashow, Bildvideo |
| `ImageFilter` | `artists: tuple[str, ...] = ()` | |

Abfrage: **eine** Semi-Join-Bedingung
`CatalogImage.id IN _tagged_with(artist_ids, include_children=True)`, also derselbe Weg wie
`tags` mit ODER. Die Bedingung kommt zu allen übrigen hinzu.

- Pfade werden ohne Rücksicht auf Groß- und Kleinschreibung aufgelöst, wie bei `tags`.
- **Unbekannte Artists** werden übergangen, etwa nach Umbenennen oder Löschen in einem
  gespeicherten Filter. Ist keiner der Artists bekannt, passt nichts. „Ann ODER (gelöscht)“
  soll weiter Ann zeigen. Bei `tags` mit UND führt ein unbekannter Tag dagegen zu keinem
  Treffer, das bleibt so.
- Nur Pfade direkt unter `artist` werden angenommen. Sonst ist es kein Artist, und der
  Server antwortet mit 422. Das verhindert, dass ein beliebiger Tag über dieses Feld
  hereinkommt.
- Das Feld wirkt in jedem Katalogtyp, wenn es gesetzt ist. Das Eingabefeld gibt es aber nur
  mit `name_tags` (Abschnitt 4). In einem Katalog ohne die Funktion kommt das Feld höchstens
  aus einem kopierten Filter und filtert dann trotzdem richtig.

Mit anderen Teilen des Filters:
- `untagged` (nur Bilder ohne Tags) zusammen mit `artists` ergibt nichts, wie heute mit
  `tags`. „ohne“ leert daher auch `artists`.
- `excludeTags` wirkt weiter. „Ann, aber ohne `artist|Ann|sketches`“ geht.
- `filterKey` sortiert `artists`. `describe` (Frontend) und `describe_filter` (Server, für
  Exporte) zeigen „🎨 Ann | Bob“.

## 4. Eingabefeld

**Ergänzung 2027-01-01:** Das Feld ist jetzt die Suche „Artist, Werk, Figur“ des einen Suchfelds
(`specs/filterleiste.md`). Vorschläge und Verhalten bleiben.

**Ort:** in der Hauptzeile der Filterleiste, nach „Bildinhalt“ und vor „Filter ▾“. Breite
wie das Namensfeld. Platzhalter „Artist …“, `aria-label` „Artist suchen“. Nur in Katalogen
mit `name_tags`, also Digital Art und Gemischt.

**Vorschläge:** Beim Tippen öffnet sich eine Liste unter dem Feld (`role="listbox"`) mit
höchstens 8 Einträgen. Jeder Eintrag zeigt:
- ein kleines Titelbild (32 px, Thumbnail in Größe 512, so teilt es den Cache mit dem
  Raster), ohne Titelbild die Initialen;
- den Namen, und wenn eine Schreibweise getroffen hat, diese dahinter gedämpft
  („≈ studio_kuma“);
- die Zahl der Bilder rechts.

Bereits gewählte Artists erscheinen nicht. Ohne Treffer steht in der Liste „Kein Artist
passt“.

**Suche und Rangfolge**, als reine Funktion `suggestArtists(artists, text, limit)` in
`artists.ts`. Der Vergleich nutzt `searchKey` (ohne Akzente, Leerzeichen, Zeichen), wie im
Tab „Artists“:
1. Der Name **beginnt** mit dem Text, auch ohne führendes „the “.
2. Der Name **enthält** den Text.
3. Eine **Schreibweise** enthält den Text.

Innerhalb einer Stufe kommen mehr Bilder zuerst, dann der Name. Ein Text unter 1 Zeichen
zeigt keine Liste.

**Tastatur:** ↑/↓ wählt in der Liste, Enter übernimmt den markierten Eintrag (ohne
Markierung den ersten). Esc schließt die Liste, ein zweites Esc leert das Feld. Backspace
im leeren Feld nimmt den zuletzt gewählten Artist wieder heraus. Ein Klick übernimmt
ebenfalls. Nach dem Übernehmen ist das Feld leer und behält den Fokus, damit ein zweiter
Artist folgen kann.

**Daten:** `GET /api/artists`, dieselbe Liste wie im Tab „Artists“. Geladen wird **bei
jedem Fokus des Feldes**. Das ist einfacher als Neuladen nach Fenster-Fokus und
Tag-Änderungen und immer aktuell. Bei 800 Artists sind das rund 90 ms auf dem Server und
gut 100 KB JSON. Eine eigene, schmalere API ist nicht nötig. Bis die Liste da ist, zeigt
sie „Lädt …“.

## 5. Chips

Gewählte Artists stehen in der Chip-Zeile **vor** den Tags, in eigener Farbe (violett,
damit sie sich von den blauen Tags abheben): „🎨 Ann ✕“, dazwischen „ODER“. Ein Klick auf
✕ nimmt den Artist heraus. Hat der Filter Artists und Tags, steht dazwischen „UND“, damit
die Verknüpfung sichtbar ist.

## 6. Zusammenspiel

- **Tag-Baum:** Wer `artist|Ann` im Baum anhakt, setzt wie bisher einen Tag. Das Feld
  ändert daran nichts. Wählt man im Feld einen Artist, der schon als Tag gewählt ist, wird
  er aus `tags` herausgenommen, sonst stünde er doppelt da.
- **Tab „Artists“:** Ein Klick auf eine Karte und „Im Katalog öffnen (ODER)“ setzen jetzt
  `artists` statt `tags` mit ODER. Der übrige Filter wird wie bisher zurückgesetzt
  (`specs/artists.md`). Danach kann man Tags mit UND dazunehmen.
- **Umbenennen, Zusammenführen, Löschen im Tag-Baum:** `useTagActions` hält `tags` und
  `excludeTags` heute schon passend (`fixFilter`). Dasselbe gilt künftig für `artists`.
  Ein umbenannter Artist bleibt gewählt, ein gelöschter fällt heraus.
- **Auswahlleiste:** „★ Titelbild: <Artist>“ bleibt, wie es ist.
- **Sammlungen und Undo:** Gespeicherte Filter tragen `artists` mit. Rückgängig betrifft
  keine Filter, dort ändert sich nichts.

## 7. Umsetzung

- Server:
  - `catalog.py`: `ImageFilter.artists`, Auflösung in `_tag_ids` (Artists getrennt, unbekannte
    übergangen, alle unbekannt → nichts), Bedingung in `_apply_filters`.
  - `catalog_api.py`: Parameter `artist` in `image_filter_query`, Prüfung „direkt unter
    `artist`“ (422).
  - `schemas.py` und `filters.py`: `FilterIn.artists`, `to_filter`, `describe_filter`.
- Frontend:
  - `types/filters.ts`: `artists` mit Standard `[]`.
  - Die Abfrageparameter und `api/body.ts`: Feld weitergeben.
  - `filters.ts`: `filterKey`, `describe`.
  - `artists.ts`: `suggestArtists`, `isArtistPath` (dieselbe Prüfung wie
    `matching.is_artist_path` auf dem Server), `initials` (aus `ArtistsView.tsx`).
  - `components/filterBar/ArtistInput.tsx` (neu): Feld, Liste, Tastatur.
  - `FilterBar.tsx`: Feld und Chips.
  - `TagMatch.tsx`: „ohne“ leert `artists`.
  - `App.tsx`: der Tab „Artists“ öffnet mit `artists`.
  - `hooks/useCatalogMeta.ts`: `fixFilter` auch auf `artists` anwenden.

## 8. Tests

- Integration (`tests/integration`):
  - Zwei Artists finden mit ODER die Bilder beider.
  - Ein Tag mit UND schränkt das weiter ein.
  - Unter-Tags zählen auch mit `children=false`.
  - Ein unbekannter Artist wird übergangen; sind alle unbekannt, passt nichts.
  - Ein Pfad nicht direkt unter `artist` ergibt 422.
  - Der Weg über `FilterIn` (Export) filtert genauso.
- Unit (`node --test`):
  - `suggestArtists`: Rangfolge Anfang, enthält, Schreibweise; „the “; mehr Bilder zuerst;
    gewählte fallen weg; höchstens 8.
  - `filterKey` und `describe` mit `artists`.
- E2E:
  - „bo“ tippen, die Liste zeigt „the Bob“, Enter übernimmt, der Chip erscheint und die
    Bildzahl stimmt.
  - Einen zweiten Artist dazunehmen, ODER.
  - Einen Tag mit UND dazunehmen, die Zahl sinkt.
  - Backspace nimmt den letzten Artist heraus.
  - Der Tab „Artists“ öffnet über `artists`.
  - In einem Katalog vom Typ Fotografie gibt es kein Feld.

## 9. Nicht Teil davon

- Artists ausschließen über das Feld. Das geht weiter mit ⊘ im Tag-Baum.
- Andere Arten von Namen (Serien, Figuren) als eigene Felder.
- Vorgeschlagene, noch nicht freigegebene Artists als Treffer (sie haben keinen Tag).
- Ein Artist-Feld im Tag-Editor oder beim Taggen.

## 10. Entschieden (2026-12-17)

1. **Ort:** Das Feld steht in der Hauptzeile der Filterleiste, nach „Bildinhalt“.
2. **Tab „Artists“:** Ein Klick auf eine Karte und „Im Katalog öffnen (ODER)“ setzen das
   Feld `artists`. Der übrige Filter wird wie bisher zurückgesetzt (Abschnitt 6).
3. **Vorgeschlagene Artists:** Sie erscheinen nicht in der Liste, auch nicht als Hinweis
   (Abschnitt 9).
