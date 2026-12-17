# Übersicht der Serien und Figuren

Stand 2026-12-17 (nach YAMM 0.94.0), umgesetzt. Wunsch: Für Serien und Figuren dasselbe wie für
die Artists. Gemeint sind Karten mit Titelbild statt langer Listen und ein schneller Filter
in der Filterleiste. Grundlage sind `specs/artists.md`, `specs/artist-filter.md` und
`specs/namen.md`.

**Begriffe.** „Serie“ meint hier eine Serie im Sinn der Namen (`kind = 'series'`, z. B.
„Final Fantasy“), nicht die Bildserien des Tabs „Serien“ (`catalog_series`). „Figur“ meint
einen Namen der Art `character` („Person“ in `specs/namen.md`). In der Oberfläche heißen
Serien hier **„Werke“**, damit sie nicht mit dem Tab „Serien“ verwechselt werden.

## 1. Ausgangslage

Gemessen am 2026-12-17 in „computer graphics“ (`digital_art`), nur lesend:

| | Anzahl | Bilder (Median) | Bemerkung |
|---|---|---|---|
| Serien (Namen `series`, freigegeben) | 160 | 72 | alle mit Tag, alle oberste Tags |
| Figuren (Namen `character`, freigegeben) | 232 | 70 | alle mit Tag, alle direkt unter einer Serie |
| Serien mit Figuren | 55 | | bis zu 20 Figuren (Final Fantasy, Dead or Alive 19) |
| vorgeschlagene Figuren | 8 | | ohne Tag |
| Bilder mit Serie oder Figur | 50.822 | | größte Serie 4.987 Bilder |

- Unter den 176 obersten Tags außer `artist` sind 160 Serien. Die übrigen 16 sind sonstige
  Tags wie „Beach“.
- 6 Figuren teilen ihren Namen mit einer anderen Figur, z. B. zweimal „Kasumi“ in
  verschiedenen Serien.
- Ordnerregeln: `/mnt/d/media/anime` mit den Ebenen `—, Serie, Figur`, dazu
  `/mnt/d/media/artists` mit `Artist, bekannt, bekannt`. Figuren liegen also auch in den
  Artist-Ordnern.
- „real stuff“ und „Standard“ haben noch keine Namen.

Heute findet man Serien nur im Tag-Baum, seit 0.93.0 in Buchstabengruppen. Die Figuren
stehen unter ihrer Serie. Einen Filter wie das Artist-Feld gibt es nicht.

## 2. Ziel

1. Ein Tab **„Figuren“** zeigt alle Werke als Karten wie im Tab „Artists“. Eine Karte mit
   Figuren öffnet deren Karten (zweite Ebene).
2. Das Feld der Filterleiste findet **Artists, Werke und Figuren**. Werke und Figuren bilden
   eine eigene ODER-Gruppe, die mit den Artists und dem Rest per UND verknüpft ist. So wird
   „Tifa von Artist Ann“ zu `Ann UND Tifa`.

Gespeichert wird wie bei den Artists nur das Titelbild und das Anheften. Alles andere ergibt
sich aus Namen, Tags und Bildern.

## 3. Wer ist ein Werk, wer eine Figur

- **Werk:** der Tag eines freigegebenen Namens der Art `series` (`catalog_names.tag_id`).
  Mehrere Namen auf einem Tag ergeben eine Karte, ihre Schreibweisen zählen alle.
- **Figur:** der Tag eines freigegebenen Namens der Art `character`. Er steht unter seinem
  Werk, also dem Werk, dessen Tag Eltern-Tag des Figur-Tags ist.
  - Eine Figur, deren Eltern-Tag kein Werk ist, gibt es heute nicht. Falls doch, steht sie
    unter „Ohne Werk“ am Ende der obersten Ebene.
- Tags ohne Namen erscheinen nicht. Ein von Hand angelegter Tag `X|Y` wird erst nach dem
  Freigeben im Tab „Namen“ zur Karte. Dieser Tab schlägt oberste Tags mit Unter-Tags
  ohnehin als Serie vor.
- Gezählt wird wie bei den Artists:
  - Bilder mit dem Tag oder einem Unter-Tag, jedes einmal.
  - Verworfene Bilder zählen getrennt und sind nie Titelbild.
  - Ein Werk zählt die Bilder seiner Figuren mit, denn sie tragen Unter-Tags.

## 4. Datenmodell

Keine neue Tabelle. **`catalog_artists` hält künftig Titelbild und Anheften jeder Karte**,
ob Artist, Werk oder Figur. Die Tabelle ist nach `tag_id` geschlüsselt und folgt dem Tag
schon beim Umbenennen, Zusammenführen und Löschen. Der Name bleibt: Eine Umbenennung wäre
eine Migration ohne Nutzen. Ein Kommentar im Modell und `CLAUDE.md` sagen, dass sie alle
Karten meint.

Eine Prüfung im Code ersetzt die bisherige „nur Tags direkt unter `artist`“. Gültig ist ein
Artist-Tag oder der Tag eines freigegebenen Namens der Art `series` oder `character`.

## 5. Abfrage

`name_tagger/artists.py` wird allgemeiner (`CardKind`, `card_kind`, `works`,
`characters_of`). Ein eigenes Modul `cards.py` war nicht nötig. Die CTE `artists` der bisherigen Abfrage wird zu `cards` mit drei Varianten:

| Liste | Karten |
|---|---|
| Artists | Kinder des obersten Tags `artist` (wie heute) |
| Werke | Tags der freigegebenen `series`-Namen |
| Figuren eines Werks | Tags der freigegebenen `character`-Namen mit `parent_id = :series` |

Kennzahlen, Titelbild-Wahl, Schreibweisen und Ordner bleiben gleich. Neu für Werke ist
**`characters`**, die Zahl ihrer Figuren. Der Ordner eines Werks kommt aus der
Ordner-Ebene „Serie“ der Regeln, der einer Figur aus „Figur“ oder „bekannt“, jeweils der
häufigste.

Aufwand, gemessen nur lesend am 2026-12-17 in „computer graphics“: die Werke rund 135 ms
(160 Werke, 50.822 Bilder), alle Figuren rund 90 ms. Das ist etwas über den 100 ms der
Artists, aber unkritisch.

## 6. API

Unter `/api/artists`, um das bisherige Muster beizubehalten:

| Methode | Pfad | |
|---|---|---|
| GET | `/api/artists/works` | alle Werke, mit `characters` und `proposed` (vorgeschlagene Serien) |
| GET | `/api/artists/works/{tag_id}` | die Figuren eines Werks, dazu das Werk selbst |
| GET | `/api/artists/characters` | alle Figuren (Suche der Werke, Feld der Filterleiste) |
| PATCH | `/api/artists/{tag_id}` | Titelbild, Anheften; gilt jetzt für jede Karte |
| GET | `/api/artists/{tag_id}/covers` | wie bisher, für jede Karte |

Eine Karte hat dieselben Felder wie ein Artist. Neu sind `kind` (`artist` | `series` |
`character`), `characters` (nur bei Werken) und `work` (der Name des Werks einer Figur).
Die Liste der Werke trägt dazu `loose`, die Figuren ohne Werk.

## 7. Tab „Figuren“

- **Ort:** ein Tab „Figuren“ direkt nach „Artists“, mit derselben Bedingung (`name_tags`).
  Ohne freigegebene Serien zeigt er einen Hinweis, der in den Tab „Namen“ führt.
- **Oberste Ebene: die Werke.** Raster, Suche, Buchstabenleiste, Sortierung, Größe,
  Anheften, Titelbild und Menü wie im Tab „Artists“ (dieselbe Komponente, Karten-Art als
  Parameter). Neue Sortierung: „Figuren“.
- **Karte eines Werks:**
  - Ein **Klick** öffnet den Katalog mit dem Werk im Filterfeld (Abschnitt 8), genau wie bei
    den Artists.
  - Hat das Werk Figuren, zeigt die Karte unten **„20 Figuren ›“**. Ein Klick darauf öffnet
    die zweite Ebene.
- **Zweite Ebene: die Figuren eines Werks.**
  - Oben steht ein Brotkrumen „Werke › Final Fantasy“ mit Rückweg (auch Esc und Alt+←).
  - Als erste Karte steht „Alle Bilder von Final Fantasy“, danach die Figuren mit Suche,
    Sortierung und Anheften.
  - Die Buchstabenleiste erscheint erst ab 40 Figuren, also heute nie.
- **Suche der obersten Ebene:** Sie findet auch Figuren. Ein Treffer bei „tifa“ zeigt das
  Werk Final Fantasy mit dem Hinweis „Figur: Tifa Lockhart“. Ein Klick auf den Hinweis führt
  in die zweite Ebene.
- **Strg+Klick:** markiert mehrere Karten. Die Leiste bietet „Im Katalog öffnen (ODER)“ und
  Anheften, wie bei den Artists.
- Gespeichert werden Sortierung, Größe und die zuletzt offene Ebene
  (`yamm.thumbnails.works`).

## 8. Filterleiste

Das Feld „Artist …“ wird zu **„Artist, Werk, Figur …“** (`aria-label` „Name suchen“).

- **Vorschläge:** Die Liste mischt alle drei Arten mit derselben Rangfolge (Anfang, enthält,
  Schreibweise; mehr Bilder zuerst). Jeder Eintrag trägt ein kleines Zeichen für seine Art:
  🎨 Artist, 📚 Werk, 👤 Figur. Bei Figuren steht das Werk dahinter („Kasumi · Dead or
  Alive“), damit gleichnamige Figuren unterscheidbar sind.
- **Neues Filterfeld `works: string[]`:** Tag-Pfade von Werken und Figuren.
  - Untereinander gilt ODER, Unter-Tags zählen immer mit.
  - Zu `artists`, den Tags und dem Rest gilt UND.
  - Unbekannte Pfade werden übergangen; sind alle unbekannt, passt nichts.
  - Der Server prüft nicht die Art der Tags. Gültig ist jeder Tag-Pfad außer einem
    Artist-Pfad, der gehört in `artists`.
  - GET-Parameter `work`, `FilterIn.works`, `ImageFilter.works`.
- **Chips:** 📚/👤 in eigener Farbe (teal), untereinander „ODER“, zu Artists und Tags „UND“.
- **Tabs:** Der Tab „Figuren“ öffnet den Katalog über `works`, wie der Tab „Artists“ über
  `artists`.
- `useTagActions` hält `works` beim Umbenennen und Zusammenführen passend, wie `artists`.

## 9. Tests

- Integration:
  - Werke und Figuren mit Kennzahlen; das Werk zählt die Bilder seiner Figuren.
  - `characters` stimmt.
  - Eine Figur ohne Werk steht unter „Ohne Werk“.
  - Titelbild und Anheften gelten für jede Karte, ein Tag ohne Namen wird abgelehnt.
  - Filter `works` mit ODER, zusammen mit `artists` per UND, unbekannte werden übergangen.
  - Ein Artist-Pfad in `works` ergibt 422.
- Unit:
  - Vorschläge über alle drei Arten.
  - Gleichnamige Figuren tragen ihr Werk.
  - Die Suche der obersten Ebene findet Werke über ihre Figuren.
- E2E:
  - Tab „Figuren“, Werk-Karte, „n Figuren ›“, Brotkrumen zurück.
  - Klick öffnet den Katalog mit dem Chip.
  - Im Feld „tif“ tippen, die Figur mit Werk erscheint.
  - Artist plus Figur ergibt die Schnittmenge.

## 10. Nicht Teil davon

- Artists einer Figur („wer hat Tifa gezeichnet“) als Kennzahl auf der Karte. Das geht über
  den Filter: Figur wählen, dann im Artist-Feld nachsehen.
- Namen der Art „Sonstiges“ (`other`).
- Bearbeiten von Namen im Tab „Figuren“. Das bleibt im Tab „Namen“, das Menü führt dorthin.
- Umbenennen der Tabelle `catalog_artists`.

## 11. Entschieden (2026-12-17)

1. **Tab:** ein eigener Tab „Figuren“ nach „Artists“, oberste Ebene sind die Werke
   (Abschnitt 7).
2. **Wort:** Die Serien aus den Namen heißen in der Oberfläche „Werke“.
3. **Filterleiste:** ein gemeinsames Feld „Artist, Werk, Figur …“ (Abschnitt 8).
4. **Klick auf ein Werk:** öffnet den Katalog. Die Figuren erreicht man über „n Figuren ›“.
