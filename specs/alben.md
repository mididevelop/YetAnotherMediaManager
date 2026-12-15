# Alben: Sammlungen mit fester Reihenfolge

Stand 2026-12-14 (nach YAMM 0.77.1), umgesetzt. Wunsch: Bilder von Hand
zusammenstellen und ordnen, damit eine Diashow (und das Video daraus) genau in dieser
Reihenfolge läuft. Das ist der offene Punkt aus `specs/diashow.md` Abschnitt 8.

## 1. Ausgangslage

- Eine **Sammlung** (`catalog_collections`) ist ein gespeicherter Filter. Welche Bilder sie
  zeigt, ergibt sich bei jedem Öffnen neu; sortiert wird nur nach Datum, Bewertung oder Name.
- Eine **Serie** hat eine feste Reihenfolge (`series_pos`) und lässt sich im Raster durch
  Ziehen und mit Knöpfen umsortieren. Ein Bild gehört aber zu höchstens einer Serie, und die
  Serie erscheint im Katalog als Stapel. Sie ist für fast gleiche Bilder gedacht.
- „Video aus Bildern“ kennt die Sortierung „von Hand“, aber nur im Dialog, bis 200 Bilder und
  ohne sie zu speichern.
- Diashow, 🎞 und eigene Show-Einstellungen hängen bereits an der Sammlung, ebenso die Adresse
  `#slideshow?collection=<id>`.

## 2. Ziel

Ein **Album** ist eine zweite Art Sammlung: eine feste Liste von Bildern in einer Reihenfolge,
die man selbst bestimmt.

- Ein Bild kann in beliebig vielen Alben sein, in jedem höchstens einmal.
- Ein Album ändert nichts an den Bildern: keine Datei, kein Feld, kein Stapel im Katalog.
- Neue Bilder kommen nur dazu, wenn man sie hinzufügt. Ein Filter ändert ein Album nie.
- Diashow, Video, eigene Show-Einstellungen und die Adresse funktionieren wie bei jeder
  Sammlung, in der Reihenfolge des Albums.

In der Oberfläche heißt es „Album“, damit es sich von den gespeicherten Filtern unterscheidet.
Beide stehen im Bereich „Sammlungen“ der Seitenleiste.

## 3. Datenmodell (Migration)

```
catalog_collections
  kind           varchar(16) NOT NULL DEFAULT 'filter'   -- CHECK: filter | album

catalog_collection_images
  collection_id  integer NOT NULL REFERENCES catalog_collections ON DELETE CASCADE
  image_id       integer NOT NULL REFERENCES catalog_images ON DELETE CASCADE
  pos            integer NOT NULL
  PRIMARY KEY (collection_id, image_id)
  INDEX (collection_id, pos)
  INDEX (image_id)                     -- für die Kaskade beim Entfernen von Bildern
```

- Vorhandene Sammlungen werden `filter` und bleiben, wie sie sind. Bei einem Album ist `filter`
  `{}` und wird nicht benutzt. Die Art einer Sammlung ändert sich nie.
- Sortiert wird nach `pos, image_id`. `pos` ist **nicht** eindeutig und darf Lücken haben: Ein
  entferntes Bild hinterlässt eine Lücke, die sein Platz bleibt, bis das Album das nächste Mal
  umsortiert wird (Abschnitt 4). Jede Änderung der Reihenfolge nummeriert neu ab 0.
- Höchstens 10 000 Bilder je Album (`MAX_ALBUM`), weil das Umsortieren alle Zeilen anfasst.

## 4. Was mit den Bildern passiert

| Vorgang | Wirkung auf das Album |
|---|---|
| Verschieben, Umbenennen, Ordner aufteilen, `yamm-relocate` | keine, das Album hängt an der Id |
| Hochskalieren, Original zurückholen, PSD→JPEG, Video umwandeln | keine, der Eintrag behält seine Id |
| Aus dem Katalog entfernen | Bild fällt heraus (Kaskade) |
| … und das zurücknehmen (↶) | Bild kommt an seinen Platz zurück |
| In den Papierkorb löschen, auch über „Duplikate“ | Bild fällt heraus |
| RAW und JPEG zum Paar verbinden | der RAW-Eintrag übernimmt die Plätze des JPEG-Eintrags |
| Begleitbild lösen | der RAW-Eintrag bleibt, der neue JPEG-Eintrag kommt in kein Album |
| Ablehnen, Datei fehlt | Bild bleibt im Album, die Diashow überspringt es wie bisher |

Dafür sind zwei vorhandene Stellen zu ergänzen:

- **`undo.py`:** `_SNAPSHOT` sichert zusätzlich `albums` (Paare `[collection_id, pos]`), ein
  `_BRING_BACK_ALBUMS` fügt sie wieder ein, sofern es das Album noch gibt. Wurde es seitdem
  umsortiert, landet das Bild ungefähr an seiner alten Stelle. Ältere Einträge ohne `albums`
  müssen weiter funktionieren.
- **`pairing.join_pair`:** Vor dem Löschen des JPEG-Eintrags gehen seine Plätze an den
  RAW-Eintrag. Ist der schon im selben Album, gilt dessen Platz.

Ein leer gewordenes Album bleibt bestehen. Dateischutz spielt keine Rolle, weil sich keine Datei
ändert. Alben gibt es in allen Katalogtypen (`specs/katalogtyp.md` Abschnitt 3). `pg_dump`
sichert sie mit, `yamm-reset` leert sie mit.

## 5. Suche und Sortierung

Ein Album wird wie eine Serie über den Katalogfilter geöffnet, nicht über eigene Endpunkte.
Export, Bearbeiten, „Alle auswählen“ und die Diashow gelten damit ohne Zusatz auch für Alben.

- `ImageFilter.collection_id`, dazu `FilterIn.collection_id` und der Query-Parameter
  `collection`. Die Id einer Filter-Sammlung oder eine unbekannte ergibt keine Treffer.
- Neue Sortierung `album` (`SortOrder.ALBUM`), nur zusammen mit `collection_id`, sonst 422.
- **Serien werden im Album nicht gestapelt:** Jedes Bild steht für sich an seinem Platz.
- Die übrigen Filter bleiben möglich („nur ★≥4 aus diesem Album“).
- `filters.describe` nennt das Album in der lesbaren Beschreibung.

## 6. API

Vorhandene Endpunkte unter `/api/catalog/collections`:

- `GET` liefert zusätzlich `kind` und bei Alben `images` (Anzahl aller Bilder).
- `POST` nimmt entweder `filter` (wie bisher) oder `image_ids` (legt ein Album an, auch leer).
  Beides oder keines: 422. `overwrite` ersetzt nur eine Filter-Sammlung durch einen Filter,
  sonst bleibt es bei 409: ein Album soll nicht durch einen gleichen Namen verloren gehen.
- `PATCH` ändert Name und `slideshow` auch bei Alben; `filter` ergibt dort 422.
- `DELETE` löscht das Album, die Bilder bleiben.

Neu, nur für Alben (bei einer Filter-Sammlung 422, unbekannt 404):

| Endpunkt | Eingabe | Wirkung |
|---|---|---|
| `POST …/{id}/images` | `image_ids` | hängt Bilder hinten an; schon enthaltene behalten ihren Platz |
| `POST …/{id}/images/remove` | `image_ids` | nimmt Bilder heraus |
| `POST …/{id}/move` | `image_ids`, `before_id` oder `null` | setzt Bilder vor ein anderes bzw. ans Ende; untereinander behalten sie ihre Reihenfolge |
| `POST …/{id}/sort` | `by`: `name`, `taken`, `reverse` | schreibt die Reihenfolge des ganzen Albums neu |

- Antwort ist jeweils die Sammlung mit neuer Anzahl, beim Hinzufügen dazu `added` und `present`
  (waren schon drin). Unbekannte Bild-Ids werden beim Hinzufügen übergangen.
- Jede Änderung sperrt zuerst die Zeile der Sammlung (`SELECT … FOR UPDATE`), damit zwei
  Fenster sich nicht gegenseitig die Nummern zerschreiben.
- `move` arbeitet mit einem Nachbarn statt einer Nummer. So stimmt das Ergebnis auch, wenn ein
  Filter Bilder des Albums ausblendet oder erst ein Teil geladen ist.

## 7. Oberfläche

- **Seitenleiste „Sammlungen“:** Alben stehen mit eigenem Zeichen und ihrer Anzahl zwischen den
  Filtern, nach Namen sortiert. ▶ 🎞 ✎ 🗑 wie bisher. „+ Album“ legt ein leeres an. Das Löschen
  fragt nach und sagt, dass die Reihenfolge verloren geht und die Bilder bleiben.
- **Hinzufügen:** In der Auswahlleiste unter „Ordnen ▾“ steht „Zu Album …“ mit den vorhandenen
  Alben und „Neues Album …“. Neue Alben beginnen in der Reihenfolge des Rasters. Ein
  ausgewählter Stapel bringt alle seine Bilder in Serienreihenfolge mit (`wholeIds`). Der
  Hinweis sagt: „12 Bilder zu ‚Urlaub‘ hinzugefügt, 3 waren schon drin.“
- **Ganzer Filter:** „Alle auswählen“ und dann „Zu Album …“. Einen eigenen Knopf gibt es nicht.
- **Geöffnetes Album:** Ein Banner wie bei der Serie zeigt Name, Anzahl, „← Zurück“ und
  „Sortieren …“. „▶ Diashow“ und 🎞 über dem Raster gelten dann für das Album. Das Album öffnet mit jeder Bewertung, mit abgelehnten und fehlenden Bildern, damit
  man alles sieht, was darin ist. Die Kacheln zeigen ihren Platz, solange kein Filter Bilder
  des Albums ausblendet.
- **Umsortieren:** Kachel oder Auswahl ziehen, oder die Knöpfe „an den Anfang, ←, →, ans Ende“
  der Auswahlleiste, wie in einer geöffneten Serie (`moveBlock`, `moveTarget` werden
  mitbenutzt). Das geht nur in der Sortierung „Album“; bei einer anderen sind die Knöpfe aus
  und erklären das im Tooltip.
- **Herausnehmen:** „Aus Album nehmen“ in der Auswahlleiste, nur im geöffneten Album. Es steht
  getrennt von „Aus dem Katalog entfernen“ und „Löschen“.
- **Filter speichern:** Solange ein Album offen ist, ist „+ Filter speichern“ gesperrt. Der
  gespeicherte Filter verlöre das Album und zeigte stattdessen den ganzen Katalog.

## 8. Diashow und Video

- `collectionSource` baut bei einem Album den Filter aus `collection_id` und der Sortierung
  `album`. Abgelehnte und fehlende Bilder sowie PDFs fallen wie bisher heraus.
- Steht „gemischt“ in den Einstellungen des Browsers, würde das die Reihenfolge von Hand
  zunichtemachen. Ein Album ohne eigene Show-Einstellungen startet deshalb immer **ungemischt**.
  Mischen geht weiter über den Start-Dialog, `M` oder `shuffle=1`. Was der Browser sich für
  andere Shows gemerkt hat, ändert ein Album dabei nicht.
- Der Video-Dialog übernimmt die Ids in ihrer Reihenfolge (`order: "grid"`), ohne die Grenze von
  200 Bildern der Sortierung im Dialog.

## 9. Nicht Teil davon

- **Rückgängig für Änderungen am Album** (hinzufügen, herausnehmen, umsortieren, löschen). Der
  Verlauf kennt heute nur Änderungen an Bildern, bei Serien ist es genauso. Strg+Z nimmt nach
  dem Umsortieren also die letzte Änderung an Bildern zurück. Der Hinweis nach „Aus Album
  nehmen“ zeigt deshalb kein ↶.
- Dasselbe Bild mehrmals in einem Album.
- Alben über mehrere Kataloge, verschachtelte Alben und eigene Titelbilder.
- Texttafeln, eigene Anzeigezeiten je Bild und Musik.
- Export der Reihenfolge in XMP oder JSON.

## 10. Tests

- **Integration (`tests/integration/test_albums.py`):** anlegen, hinzufügen (mit schon
  enthaltenen und unbekannten Bildern), herausnehmen, verschieben (Anfang, Mitte, Ende, mehrere
  auf einmal), sortieren, Grenze `MAX_ALBUM`; ein Bild in zwei Alben; 409 und 422 aus
  Abschnitt 6; Seiten in Albumreihenfolge, auch mit Bewertungsfilter; keine Stapel im Album.
- **Lebenslauf:** Entfernen und Zurücknehmen bringt das Bild an seinen Platz, auch wenn das Album
  inzwischen gelöscht ist (dann ohne Platz); ein Undo-Eintrag ohne `albums`; das RAW-Paar erbt
  den Platz; Verschieben der Datei ändert nichts.
- **Migration:** Vorhandene Sammlungen behalten Filter und Show-Einstellungen.
- **Rein (`npm test`):** Der Filter eines Albums wird zu `collection_id` und `album`; ein Album
  ohne eigene Einstellungen startet ungemischt.
- **E2E:** Auswahl in ein neues Album, öffnen, ziehen, neu laden: Die Reihenfolge steht noch. Die
  Diashow läuft in dieser Reihenfolge. „+ Filter speichern“ ist im Album gesperrt.

## 11. Umsetzung in Schritten

1. ✓ Migration `d7f9b1c3e579`, Modell und `albums.py`, API. Die Sammlungen haben jetzt einen
   eigenen Router (`collections_api.py`, vorher in `manage_api.py`).
2. ✓ Filter `collection_id` und Sortierung `album`.
3. ✓ Lebenslauf: Undo und RAW-Paare.
4. ✓ Oberfläche: Seitenleiste, „Zu Album …“ (`AlbumDialog`), geöffnetes Album
   (`AlbumBanner`, `useAlbumActions`). Das Umsortieren teilen sich Serie und Album
   (`useReorder`); die Liste der Sammlungen lädt `useCollections` einmal für Seitenleiste und
   Katalogansicht.
5. ✓ Diashow und Video.
6. ✓ README, CHANGELOG, Verweise in `specs/diashow.md`.

## 12. Entscheidungen (2026-12-14)

1. **Es heißt „Album“.**
2. **Neue Bilder kommen immer ans Ende**, umsortiert wird danach.
3. **Kein Rückgängig für Alben**, vorerst (Abschnitt 9).
