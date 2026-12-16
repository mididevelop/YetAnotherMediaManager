# Namen: Tags aus Datei- und Ordnernamen

Stand 2026-12-14 (nach YAMM 0.81.0), umgesetzt. Wunsch: ein Katalogtyp für Digital Art (CGI,
digitale Malerei), der Artists, Serien und Personen aus Datei- und Ordnernamen erkennt und die
Bilder damit taggt. In den Dateinamen trennen meist `_` und `-` die Teile, eine feste
Reihenfolge gibt es nicht.

## 1. Ausgangslage (gemessen an einem Katalog mit 75.469 Bildern)

- Nur ein kleiner Teil der Bilder ist getaggt. Viele Ordner sind nach Artists, Serien
  oder Personen benannt, viele Dateinamen bestehen nur aus Ziffern oder Hashwerten.
- Bloßes Vergleichen trifft daneben: „maya“ auch in `autodesk_maya`, „rachel“ auch in
  `rachel_amber`, „aki“ in `date_aki_0`. Ordner und Tags schreiben sich verschieden („the last
  of us“ / `last of us`, „horzion zero dawn“).
- Deshalb gibt man **Namen** frei, nicht Bilder: rund 490 Zeilen statt zehntausender Tags.

## 2. Katalogtyp und Funktion

`digital_art` („Digital Art“) hat die Funktionen von `generative` und dazu `name_tags`
(Ergänzung 2026-12-15: ohne Prompts und Bildmodell, `specs/katalogtyp.md`);
`mixed` hat wie immer alle. Ohne `name_tags` gibt es den Tab „Namen“ nicht, `/api/names`
antwortet mit 403 und ein Import vergibt keine Tags aus Namen. Schon vergebene bleiben.

## 3. Ordnerregeln (`catalog_name_rules`)

Eine Regel nennt einen Ordner und je Ebene darunter, wonach die Ordner benannt sind: Artist,
Serie, Person oder nichts. Beispiele: `/mnt/d/media/artists` → Artist;
`/mnt/d/media/serien` → nichts, Serie, Person. Eine Person braucht eine Serie darüber.
Die Ebene **„Serie oder Person“** passt, wo beides gemischt liegt (`artists/<Artist>/tifa`
neben `artists/<Artist>/overwatch/mercy`): Ein Ordner dort zählt als die bekannte Serie oder
Person dieses Namens, unter einer Serie zuerst als deren Person; eine Person auch nach dem
Anfang ihres Namens (`tifa` → „tifa lockhart“), wenn ihn nur eine trägt. Ist unklar, welcher
Name gemeint ist (zwei Personen „kasumi“ ohne Serie darüber), zählt der Ordner nicht. Diese
Ebene schlägt keine neuen Namen vor. Vorgeschlagen wird für `artists` Artist, Serie oder
Person, Serie oder Person. Gibt es
für einen Ordner keine Regel, schlägt YAMM sie vor: jeden obersten Ordner namens `artists` (oder
`artist`) und Ordner mit einer Ebene, auf der mindestens fünf Ordner (und 10 %) wie eine Serie
aus den Tags heißen. In und über Ordnern mit eigener Regel wird nichts vorgeschlagen. Wird ein
Ordner verschoben oder gelöscht, folgt die Regel.

## 4. Namen (`catalog_names`)

Ein Name hat Art (`artist`, `series`, `character`, `other`), Bezeichnung, weitere
Schreibweisen, bei Personen die Serie, einen Ziel-Tag, „überall zählen“ und einen Zustand
(`proposed`, `approved`, `ignored`). Der Lauf schlägt vor:

- **aus den Ordnern der Regeln**; `a aka b` ergibt einen Namen mit zwei Schreibweisen. Nicht
  vorgeschlagen werden Ordner, die mit `_` anfangen oder nur sortieren (`misc`, `videos`,
  Nummern), und als Person nur Ordner mit mindestens 10 Bildern, höchstens drei Wörtern und
  ohne lange Nummern (aus 9.278 Unterordnern wurden so rund 200 Personen).
- **aus den vorhandenen Tags**: oberste Tags mit Unter-Tags sind Serien, ihre Unter-Tags
  Personen, die übrigen „Sonstiges“.
- **Schreibweisen aus den Dateinamen**: zusammengeschrieben (`studiokuma`) und bei Artists mit
  oder ohne übliche Endung (`rrosteksfm`, `fireboxstudio`).

Ziel-Tag: `artist|<Name>`, `<Serie>`, `<Serie>|<Person>`. Ein vorhandener Tag wird erkannt,
auch mit anderen Trennzeichen oder ohne „the“; ist er nur ähnlich, wird er als zu prüfen
markiert. Heißt ein oberster Tag ohne Unter-Tags wie ein Artist, geht er beim Freigeben im
Artist-Tag auf.

## 5. Wann ein Name zählt (`name_tagger/matching.py`)

Pfad und Dateiname werden an allem getrennt, was kein Buchstabe und keine Ziffer ist. Es zählen
nur ganze Wörter; hängt an einem Namen eine Zahl oder ein Hashwert (`yagskie6f42387d…`,
`rachel_amber457408`), wird sie abgetrennt. **Der längste Name gewinnt**, auch ein noch nicht freigegebener oder
ignorierter: „autodesk maya“ zu ignorieren hält „maya“ daraus fern. Ein Name zählt

1. im eigenen Ordner (nach den Regeln) immer,
2. als Person, wenn ihre Serie im Pfad vorkommt,
3. sonst nur mit „überall zählen“ und wenn kein zweiter Name genauso heißt (ein ignorierter
   stört nicht, ein nur vorgeschlagener keinen freigegebenen).

Alles andere ist „unsicher“ und wird nur gezählt. „Überall zählen“ ist anfangs aus bei
Personen mit nur einem Wort und bei einzelnen Wörtern bis fünf Zeichen.

## 6. Vergeben und zurücknehmen

- Der Job `names` (Warteschlange „Katalog“) sucht neue Namen, zählt alle und vergibt die Tags
  der freigegebenen. Er läuft auf Knopfdruck, nach jeder Änderung in der Oberfläche und nach
  jeder Katalogprüfung (also jedem Import), sobald die Namensliste benutzt wird. 75.469
  Bilder: rund 2 s, mit 76.000 neuen Tags 6 s.
- Vergebene Tags haben in `catalog_image_tags` die Quelle `name`. Hat ein Bild den Tag oder
  einen Unter-Tag schon, kommt nichts dazu; ein Serien-Tag aus Namen weicht dem Personen-Tag.
- `catalog_name_tags` merkt sich, was vergeben wurde. Einen von Hand entfernten Tag vergibt
  YAMM deshalb nicht wieder, auch nicht nach Zurücknehmen und erneutem Freigeben.
- „Zurücknehmen“ und „Ignorieren“ entfernen die Tags der Quelle `name`; von Hand vergebene
  bleiben. Die Tags selbst bleiben bestehen.
- „Vergessen“ nimmt vorgeschlagene und ignorierte Namen aus der Liste, z. B. nach einer falschen
  Ordnerregel. Was Regeln und Tags noch ergeben, schlägt der nächste Lauf wieder vor; eine Serie,
  deren Personen bleiben, wird nur wieder vorgeschlagen.
- Der Verlauf (Strg+Z) kennt diese Vergaben nicht, dafür gibt es „Zurücknehmen“. Einen von
  Hand entfernten Tag holt er wie sonst zurück.
- Umbenennen oder Zusammenführen eines Tags nimmt den Namen mit; wird der Tag gelöscht, ist
  der Name wieder vorgeschlagen.

## 7. Oberfläche und API

Tab „Namen“: Ordnerregeln, Liste nach Zustand mit Filtern, „Eindeutige auswählen“, Freigeben,
Ignorieren, Zurücknehmen, Vergessen. **Zu prüfen** sind ähnliche Tags, aufgehende Tags, „Sonstiges“ und
Serien aus einem Wort, die auch außerhalb ihres Ordners zählen („control“). Ein Klick auf den
Namen zeigt Beispielbilder (unsichere zuerst) und das Bearbeiten mit „zusammenlegen …“.

`GET /api/names`, `PUT /rules`, `POST /scan`, `POST /` (von Hand), `POST /approve`, `/ignore`,
`/reset`, `/forget` (`ids`), `PATCH /{id}`, `POST /{id}/merge`, `GET /{id}/examples`. Bilder nennen Tags
nur aus Namen in `name_tags`.

## 8. Nicht Teil davon

- Häufige Namensteile vorschlagen, die weder Ordner noch Tag sind.
- Umbenennen von Dateien oder Ordnern nach den erkannten Namen.
