# Artist-Übersicht

Stand 2026-12-16 (nach YAMM 0.91.0), umgesetzt. Wunsch: Ein Katalog
vom Typ „Digital Art“ hat beinahe 800 Artist-Ordner. Als Liste im Katalog (Ordnerbaum und
Tag-Baum) wird das lang und unübersichtlich. Gesucht ist eine bessere Darstellung.

## 1. Ausgangslage

- Gemessen im Katalog „computer graphics“ (`digital_art`, 82.303 Bilder): Unter
  `/mnt/d/media/artists` liegen 98 Artist-Ordner mit 34.224 Bildern (auf der Platte sind es
  113). Die Ordnerregel lautet `artist, known, known`. In `catalog_names` stehen 88
  freigegebene und 10 vorgeschlagene Artists. Es gibt 88 Tags `artist|…` mit zusammen 28.143
  Bildern, zwischen 5 und 2.289 je Artist, im Median 151. Die übrigen Artists sind noch nicht
  importiert: Insgesamt sind es 457 + 337 = **794 Artist-Ordner**. Die Übersicht ist auf
  **mehr als 1000** ausgelegt.
- Artists findet man heute an zwei Stellen, beide als flache Liste:
  - **Katalog-Ordner** (`FolderTree.tsx`): `artists/` hat ein Kind je Artist.
  - **Tags** (`TagTree.tsx`): `artist` hat einen Unter-Tag je Artist (Ziel-Tag der Namen,
    `specs/namen.md` Abschnitt 4).
- Beide Bäume haben einen Schnellfilter. Der hilft, wenn man den Namen kennt, aber nicht
  beim Stöbern. Ein Name sagt oft wenig, ein Bild erkennt man sofort wieder.
- Der Tab „Namen“ verwaltet die Artists (Freigeben, Schreibweisen), zeigt sie aber nicht
  als Galerie.

## 2. Ziel

Ein neuer Tab **„Artists“** zeigt alle Artists des Katalogs als **Raster aus Karten**. Jede
Karte hat ein Titelbild, den Namen und die Zahl der Bilder. Suche, Buchstabenleiste und
Sortierung machen 1000 Karten handhabbar. Angeheftete Artists stehen oben. Ein Klick öffnet
den Katalog, gefiltert auf diesen Artist.

**Die Übersicht ist eine Ansicht, keine neue Verwaltung.** Artists bleiben Tags unter
`artist`, Namen und Schreibweisen bleiben im Tab „Namen“. Neu gespeichert werden nur das
Titelbild und das Anheften (Abschnitt 4).

## 3. Wer ist ein Artist

Ein Artist ist **jeder direkte Unter-Tag von `artist`**, also `artist|<Name>`. Darunter
fallen Tags aus freigegebenen Namen (Quelle `name`), von Hand angelegte Tags und Tags aus
dem Darktable-Import. Gibt es keinen obersten Tag `artist`, ist die Liste leer.

- Gezählt werden die Bilder mit dem Tag **oder einem seiner Unter-Tags**, jedes Bild nur
  einmal. Nicht gezählt werden entfernte Bilder (wie überall im Katalog) und verworfene
  Bilder. Diese stehen getrennt in den Kennzahlen.
- Ein Artist ohne Bilder erscheint trotzdem, gedimmt und mit „0“, damit ein frisch
  freigegebener Name nicht verschwindet.
- Hat der Tag einen Namen in `catalog_names` (`tag_id`), kommen dessen Schreibweisen für die
  Suche und dessen Ordner dazu. Mehrere Namen auf einem Tag sind möglich (zusammengelegt).
  Dann zählen alle Schreibweisen.
- **Vorgeschlagene Artists** (`kind = 'artist'`, `state = 'proposed'`) haben noch keinen Tag
  und erscheinen nicht als Karte. Über dem Raster steht ein Hinweis „10 Artists warten auf
  Freigabe“, der in den Tab „Namen“ führt, gefiltert auf Artists und den Zustand „vorgeschlagen“.

## 4. Datenmodell

Neue Tabelle je Katalog (Migration):

```
catalog_artists
  tag_id     integer PRIMARY KEY REFERENCES catalog_tags(id) ON DELETE CASCADE
  cover_id   integer NULL REFERENCES catalog_images(id) ON DELETE SET NULL
  pinned_at  timestamptz NULL          -- angeheftet seit; NULL = nicht angeheftet
```

- Eine Zeile gibt es nur, wenn etwas davon gesetzt ist. Sind beide Felder leer, wird die
  Zeile gelöscht.
- Weil der Schlüssel der Tag ist, folgen Titelbild und Anheften dem Umbenennen eines Tags.
  Beim **Zusammenführen** zweier Artist-Tags gewinnt das Ziel. Hat es keine Zeile,
  übernimmt es die der Quelle (in `tagging.merge_tag`, gleiche Transaktion). Wird der Tag gelöscht,
  geht die Zeile mit.
- Ein Titelbild, das gelöscht, aus dem Katalog entfernt oder verworfen wurde oder den Tag
  nicht mehr trägt, gilt als ungültig. Dann greift die Vorgabe (siehe unten), und die Karte
  zeigt ein anderes Bild. **Ein verworfenes Bild bleibt nie Titelbild**, auch kein von
  Hand gewähltes. Die Spalte wird dafür nicht geändert: Wird das Bild wieder angenommen
  (oder kommt es durch Strg+Z zurück), ist es wieder Titelbild.
- Ein verworfenes Bild lässt sich nicht als Titelbild wählen (Abschnitt 6).
- **Vorgabe für das Titelbild** (ohne gültiges `cover_id`): das Bild des Artists mit der
  höchsten Bewertung, nicht verworfen, kein Video. Bei Gleichstand gewinnt das zuletzt
  importierte. Hat der Artist nur Videos, nimmt YAMM das Posterbild des neuesten Videos.
- Das Anheften gilt für den Katalog, nicht für den Browser. Damit sieht jedes Fenster
  und jeder Rechner dieselben angehefteten Artists.
- Die Undo-Liste (`catalog_undo`) zeichnet Titelbild und Anheften nicht auf. Beides ist
  mit einem Klick zurückgedreht.

## 5. Abfrage (`name_tagger/artists.py`)

Eine Abfrage liefert alle Artists auf einmal. Bei 1000 Artists sind das rund 150 KB JSON.
Paging lohnt sich nicht, denn Suche, Buchstabenleiste und Sortierung brauchen ohnehin die
ganze Liste im Client.

Je Artist:

| Feld | Inhalt |
|---|---|
| `tag_id`, `tag_path`, `label` | Tag; `label` ist der letzte Teil des Pfads |
| `spellings` | Schreibweisen aller Namen auf dem Tag (ohne `label`) |
| `named` | ein Name der Liste (Tab „Namen“) gibt den Tag |
| `images` | Bilder und Videos, nicht verworfen, mit Unter-Tags, jedes Bild einmal |
| `videos` | davon Videos |
| `rated`, `rejected` | bewertet (≥ 1 Stern), verworfen |
| `avg_rating` | Mittel der bewerteten Bilder, `null` ohne Bewertung |
| `last_imported` | jüngstes `imported_at` |
| `cover_id`, `cover_chosen` | Titelbild (gewählt oder Vorgabe); `cover_chosen` = von Hand |
| `pinned_at` | angeheftet seit oder `null` |
| `folder` | Artist-Ordner nach den Namensregeln, der die meisten seiner Bilder hält, oder `null` |

Ein `GROUP BY` über `catalog_image_tags` ⋈ Unter-Tags von `artist` ⋈ `catalog_images`.
Das Titelbild der Vorgabe kommt aus `DISTINCT ON (tag_id)`, sortiert nach Bewertung und
Importzeit. Die Bilder werden nur einmal verbunden (`members AS MATERIALIZED`). Ziel: **unter
300 ms** bei 100.000 Bildern und 1000 Artists. Gemessen am 2026-12-16 im Katalog „computer
graphics“ (82.303 Bilder, 88 Artists, 28.143 Artist-Bilder): rund 90 ms. Der Index
`ix_catalog_image_tags_tag_image` (`tag_id, image_id`) trägt die Abfrage. Einen Cache gibt es
nicht.

Zusätzlich im Ergebnis: `proposed` (Zahl der vorgeschlagenen Artists, Abschnitt 3) und
`total`.

## 6. API (`thumbnail_viewer/artists_api.py`, Präfix `/api/artists`)

| Aufruf | Wirkung |
|---|---|
| `GET /api/artists` | Liste aus Abschnitt 5 |
| `PATCH /api/artists/{tag_id}` | `{"cover_id": 123 \| null}` und/oder `{"pinned": true \| false}` |
| `GET /api/artists/{tag_id}/covers?limit=60` | Kandidaten für das Titelbild: die nicht verworfenen Bilder des Artists nach Bewertung, dann neueste |

- Alle Aufrufe brauchen `Feature.NAME_TAGS` (`digital_art`, `mixed`). Ohne die Funktion
  antworten sie mit 403, wie `/api/names`.
- `PATCH` prüft, ob der Tag direkt unter `artist` liegt (sonst 404) und ob das Titelbild den
  Tag oder einen Unter-Tag trägt und nicht verworfen ist (sonst 422).
- Der Dateischutz (`protect_files`) spielt keine Rolle, denn es werden keine Dateien
  berührt.

## 7. Oberfläche

### 7.1 Tab und Kopfzeile

- Tab **„Artists“** in `ModeTabs` zwischen „Themen“ und „Duplikate“, nur mit
  `Feature.NAME_TAGS` (wie „Namen“). Das Icon ist eine Palette oder ein Pinsel.
- Kopfzeile:
  - **Suche** („Artist suchen …“): findet Namen und Schreibweisen, unabhängig von Groß- und
    Kleinschreibung und Akzenten. `studiokuma` findet „Studio Kuma“, Leerzeichen und
    Trennzeichen zählen also nicht. Esc leert die Suche. Taste `/` setzt den Fokus.
  - **Sortierung**: Name (Vorgabe), Bilder, Zuletzt importiert, Bewertung (Mittel,
    Artists ohne Bewertung zuletzt), jeweils auf- oder absteigend.
  - **Nur …**: „mit unbewerteten Bildern“, „ohne gewähltes Titelbild“. Das hilft beim
    Aufräumen.
  - Kartengröße mit dem vorhandenen `TileSizeSlider`, eigener Wert für diesen Tab.
  - Zähler „812 Artists · 312.405 Bilder“. Bei aktiver Suche: „23 von 812“.
- Sortierung, Filter und Kartengröße merkt sich der Browser (`storage.ts`), die Suche nicht.

### 7.2 Buchstabenleiste

- In der linken Seitenleiste (sonst leer; seit 2026-12-20), als Liste `★ Angeheftet`,
  `#`, `A` … `Z` mit der Zahl der Karten je Buchstabe. `★` steht für die angehefteten
  Artists, `#` für Ziffern und Zeichen. Buchstaben ohne Artist sind gedimmt und nicht
  klickbar. Ein Tooltip nennt die Zahl („S · 74 Artists“). Ist die Seitenleiste
  eingeklappt, steht die Leiste senkrecht am rechten Rand des Rasters (nur die Buchstaben).
  Bei einer anderen Sortierung nennt die Seitenleiste, dass es die Buchstaben nur bei der
  Sortierung nach Name gibt.
- Ein Klick springt zur ersten Karte des Buchstabens. Beim Scrollen ist der Buchstabe der
  obersten sichtbaren Karte hervorgehoben.
- Einsortiert wird nach dem ersten Buchstaben des Labels ohne führendes „the “. Akzente
  zählen zum Grundbuchstaben (`É` → E).
- Die Leiste gibt es nur bei der Sortierung nach Name. Bei anderen Sortierungen fehlt sie,
  weil die Buchstaben dann nicht zusammenhängen.
- Bei der Sortierung nach Name stehen Zwischenüberschriften (`A`, `B`, …) über den Gruppen.

### 7.3 Angeheftet

- Angeheftete Artists stehen in einer eigenen Reihe **„Angeheftet“** über dem Raster,
  sortiert nach Name. Bei aktiver Suche erscheinen sie nur, wenn sie passen.
- Im Raster darunter erscheinen sie noch einmal. So bleibt das Alphabet vollständig und die
  Buchstabenleiste stimmt.
- Angeheftet wird mit dem ☆ auf der Karte (beim Darüberfahren sichtbar, angeheftet immer
  als ★) oder über das Kartenmenü.

### 7.4 Karte

```
┌──────────────────────┐
│                      │
│      Titelbild       │  ← Thumbnail (gleicher Cache wie das Raster),
│                      │    beschnitten auf 4:5, loading="lazy"
│ ★              ▶ 12  │  ← angeheftet; Zahl der Videos, falls vorhanden
├──────────────────────┤
│ Studio Kuma      1.204│  ← Name (abgeschnitten, voller Name im Tooltip), Bilder
│ ███████░░░  ★ 3,8    │  ← Anteil bewertet; Mittel der Bewertung
└──────────────────────┘
```

- **Klick** öffnet den Tab „Katalog“ mit dem Artist `artist|<Name>` samt Unter-Tags im
  Artist-Feld des Filters (seit dem Artist-Feld, `specs/artist-filter.md`; vorher Tags mit ODER).
  Die übrigen Filter werden zurückgesetzt, wie bei „im Katalog öffnen“ im Tab „Serien“.
  - Der Ordnerbaum „Katalog-Ordner“ links klappt bis zum Ordner des Artists auf (`folder`,
    Abschnitt 5; ist der Abschnitt eingeklappt, öffnet er sich), scrollt ihn in die Mitte
    und rahmt ihn violett. Gefiltert wird nach dem Ordner nicht. Die Markierung endet mit
    dem Artist-Filter.
  - Wird der letzte Artist (bzw. das letzte Werk im Tab „Figuren“) im Filter mit „✕“
    geschlossen, geht es zurück in die Übersicht, an die Stelle, an der sie verlassen
    wurde (wie bei Serien und Themen). Wer den Filter anders verlässt, bleibt im Katalog.
- **Strg+Klick auf mehrere Karten** markiert sie. Eine Leiste unten bietet dann
  „Im Katalog öffnen (ODER)“ und „Anheften“ bzw. „Lösen“ für alle. Esc hebt die Markierung
  auf.
- **Kartenmenü** (⋯):
  - Anheften oder Lösen
  - Titelbild wählen … (Abschnitt 7.5)
  - Titelbild zurücksetzen (nur bei einem von Hand gewählten)
  - Im Tab „Namen“ zeigen (Schreibweisen, Regeln). Gibt es keinen Namen, ist der Punkt
    deaktiviert.
  - Ordner zeigen: Ordneransicht auf dem Ordner der Regel, falls bekannt
- Gedimmt erscheinen Artists ohne Bilder. Ein Platzhalter mit Initialen steht dort, wo es
  kein Titelbild gibt.

### 7.5 Titelbild wählen

- Ein Dialog zeigt bis zu 60 Kandidaten (`/covers`) als kleines Raster. Ein Klick wählt das
  Bild und schließt den Dialog.
- Zusätzlich bietet die Auswahlleiste im Katalog (untere Zeile, wie „★ Als Titelbild“ der
  Serien) bei genau einem ausgewählten Bild **„★ Titelbild: <Artist>“** an, für jeden Artist-Tag des Bildes einen
  Knopf (höchstens drei). Ein verworfenes Bild bekommt keinen.

### 7.6 Leerer Zustand

- Ohne Tag `artist`: „Noch keine Artists. Artists entstehen aus Ordnerregeln und Namen im
  Tab ‚Namen‘.“ Dazu ein Knopf, der dorthin führt.
- Mit Suche ohne Treffer: „Kein Artist passt zu ‚…‘.“ Vorgeschlagene Namen nennt der
  Hinweis über dem Raster (Abschnitt 3).

### 7.7 Aktualität

Die Liste wird beim Öffnen des Tabs und beim Fokus des Fensters neu geladen, außerdem wenn
die App die Bilder neu lädt (Import, Namen-Job aus dem Tab „Namen“, `reloadKey`). Ein
`PATCH` ändert die Karte sofort, ohne die ganze Liste neu zu laden.

## 8. Leistung im Browser

- Statt einer Virtualisierung steht das Raster in Abschnitten (ein Buchstabe, bei anderen
  Sortierungen je 60 Karten) mit `content-visibility: auto`: Der Browser zeichnet nur, was
  auf dem Schirm ist, die Karten bleiben aber im DOM. So springt die Buchstabenleiste mit
  `scrollIntoView`, und die Suche des Browsers (Strg+F) findet jeden Artist. Die
  Titelbilder laden erst beim Scrollen (`loading="lazy"`).
- Thumbnails kommen aus dem vorhandenen Cache (`/api/catalog/images/{id}/thumbnail`, Größe
  512 wie im Katalograster). Es wird nichts neu berechnet.
- Suche und Sortierung laufen im Client über die geladene Liste (unter 5 ms bei 1000
  Einträgen). Die Suche wartet 100 ms nach dem letzten Tastendruck.

## 9. Tests

- Abfrage: Unter-Tags zählen mit, jedes Bild nur einmal. Verworfene und entfernte Bilder
  zählen nicht in `images`. Ein Artist ohne Bilder erscheint. Ein Tag zwei Ebenen unter
  `artist` ist kein eigener Artist. Die Vorgabe für das Titelbild folgt der Bewertung und dann
  der Importzeit. Ein ungültiges gewähltes Titelbild fällt auf die Vorgabe zurück und kommt
  wieder, wenn das Bild zurückkommt.
- Zusammenführen und Umbenennen nehmen Titelbild und Anheften mit, Löschen entfernt sie.
- API: 403 ohne `Feature.NAME_TAGS`, 404 für einen Tag außerhalb von `artist`, 422 für ein
  Titelbild ohne den Tag.
- Frontend (`artists.test.ts`): Einsortieren in die Buchstabenleiste (Akzente, „the “,
  Ziffern), Suche über Schreibweisen ohne Leer- und Trennzeichen, Sortierung mit
  `null`-Bewertungen am Ende.
- Messung der Abfrage mit 1000 erzeugten Artists und 100.000 Bildern, Ergebnis hier
  eintragen.

## 10. Nicht Teil davon

- **A–Z-Gruppen im Ordner- und Tag-Baum** der Seitenleiste. Das ist ein eigener, kleiner
  Schritt für alle Kataloge und Knoten mit vielen Kindern. Er hilft auch außerhalb von
  Digital Art und steht in keiner Abhängigkeit zu dieser Übersicht.
- Eine Artist-Seite mit eigener Beschreibung, Links oder Herkunft. Bei Bedarf käme das
  später als Feld an `catalog_artists`.
- Dieselbe Übersicht für Serien oder Personen aus Namen. Die Abfrage ist so gebaut, dass
  ein anderer oberster Tag später möglich ist, gebaut wird aber nur `artist`.
- Artist-Vorschläge per Bildähnlichkeit (SigLIP), z. B. „sieht aus wie Artist X“.
- Ein Artist-Feld in der Filterleiste mit Autovervollständigung. Das wäre eine gute
  Ergänzung, aber ein eigener Schritt.

## 11. Entschieden (2026-12-16)

1. **Herkunft der 800:** Die übrigen Artists sind noch nicht importiert. Insgesamt sind es
   457 + 337 = 794 Artist-Ordner.
2. **Verworfene Bilder:** Ein verworfenes Bild ist nie Titelbild, auch kein von Hand
   gewähltes. Dann zeigt die Karte ein anderes Bild (Abschnitt 4).
3. **Klick auf eine Karte:** Die übrigen Filter werden zurückgesetzt (Abschnitt 7.4).
