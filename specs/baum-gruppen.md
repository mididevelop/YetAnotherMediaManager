# Buchstabengruppen in Ordner- und Tag-Baum

Stand 2026-12-17 (nach YAMM 0.92.0), umgesetzt. Wunsch: Der Tab „Artists“ (`specs/artists.md`)
löst das Stöbern. In der Seitenleiste des Katalogs bleiben die Artists aber lange flache
Listen. Das betrifft den Ordnerbaum unter `artists/` und den Tag-Baum unter `artist`, beide
mit bald rund 800 Einträgen. Gesucht ist eine Darstellung, in der man darin wieder
navigieren kann.

## 1. Ausgangslage

Gemessen am 2026-12-17, nur lesend:

| Katalog | Ebene | Kinder | Art der Namen |
|---|---|---|---|
| computer graphics | Ordner `artists/temon` | 194 | Werktitel, meist `commission_-_…` |
| computer graphics | Ordner `hentai/series` | 180 | gemischt: Titel, Nummern, `021_hentai` |
| computer graphics | Ordner `artists` | 87 (später ≈ 800) | Artist-Namen |
| computer graphics | Tag `artist` | 88 (später ≈ 800) | Artist-Namen |
| computer graphics | oberste Tag-Ebene | 159 | gemischt |
| real stuff | Ordner `mixed serien/Serien_I` … | je ≈ 100 | `S01_012`, `S01_019`, … |

- `FolderTree.tsx` (mit `folderTree.ts`) zeigt die Ordner wie der Explorer. Unterordner sind
  nach Namen sortiert (`localeCompare`, numerisch). Aufgeklappte Ordner stehen in
  `localStorage` (`yamm.thumbnails.openFolders`).
- `TagTree.tsx` zeigt die Tags in der Reihenfolge des Servers (`ORDER BY path`). Alles ist
  aufgeklappt, bis man zuklappt. Das Zuklappen wird nur im Speicher gehalten.
- Beide Bäume haben einen Schnellfilter. Beide werden auch in der Seitenleiste der Duplikate
  verwendet (`DuplicateSidebar.tsx`).
- Folge: Wer `artist` aufklappt, bekommt 800 Zeilen. Den Rest des Baums erreicht man nur noch
  durch langes Scrollen.

Die Tabelle zeigt auch: Buchstaben allein reichen nicht. Unter `Serien_I` beginnt alles mit
„S“, unter `temon` fast alles mit „C“.

## 2. Ziel

Eine Ebene mit vielen Kindern zeigt **Gruppen statt Einträge**. Eine Gruppe ist eine
zugeklappte Zeile wie „A · 37“, ein Klick klappt sie auf. Sind die Buchstaben zu ungleich
verteilt, werden Blöcke gebildet wie im Lexikon: „Co – Cz“.

**Die Gruppen sind reine Anzeige.** Es gibt keine Migration, keine Änderung an der API und
nichts Neues in der Datenbank. Ordner und Tags bleiben, wie sie sind.

## 3. Wann gruppiert wird

- Eine Ebene wird gruppiert, wenn sie **mindestens 40 Kinder** hat (`GROUP_FROM = 40`). Das
  gilt für jede Ebene, auch für die oberste. Darunter bleibt alles wie heute.
- Das gilt in beiden Bäumen, in der Katalog-Seitenleiste und in der Seitenleiste der
  Duplikate.
- Kein Schalter in den Einstellungen. Die Schwelle ist eine Konstante im Code.

## 4. Gruppenbildung

Eine reine Funktion `groupEntries(entries, labelOf)` in `treeGroups.ts`. Sie gibt `null`
zurück (nicht gruppieren) oder eine Liste von Gruppen `{ key, label, entries }`.

1. **Sortierschlüssel:** Es gilt dieselbe Regel wie in der Artist-Übersicht. Akzente fallen
   weg, Groß- und Kleinschreibung zählt nicht, und ein führendes „the “ wird übergangen.
   „the Bob“ steht also unter B. Zahlen werden numerisch verglichen. In einer gruppierten
   Ebene werden die Einträge nach diesem Schlüssel sortiert. Ungruppierte Ebenen behalten
   ihre heutige Reihenfolge.
2. **Buchstaben:** Jeder Eintrag kommt unter den ersten Buchstaben seines Schlüssels (A–Z).
   Alles andere kommt unter „#“: Ziffern, Zeichen, andere Schriften. Leere Buchstaben
   erscheinen nicht. „#“ steht vorn, wie in der Buchstabenleiste der Artists.
3. **Zu große Gruppe:** Hat eine Gruppe mehr als 60 Einträge (`BLOCK_MAX`), wird sie in
   aufeinanderfolgende Blöcke von höchstens 60 geteilt. Jeder Block heißt nach dem
   **kürzesten Präfix**, das ihn von seinen Nachbarn unterscheidet, also etwa „Co – Cz“,
   „S01_0 – S01_4“ oder „021 – 098“. Blöcke werden möglichst gleich groß.
4. **Nur eine Gruppe:** Landen alle Einträge in einem Buchstaben, entfällt die
   Buchstabenstufe. Die Ebene zeigt direkt die Blöcke aus Schritt 3. Beispiel `Serien_I`:
   zwei Blöcke „S01_0 – S01_4“ und „S01_5 – S01_9“ statt einer Gruppe „S“ mit 100 Einträgen.
5. **Kleine Gruppen:** Hätte eine Ebene nur aus Buchstaben weniger als 3 Gruppen, wird nicht
   gruppiert: Zwei Klicks für zwei Buchstaben helfen niemandem. Sind Blöcke entstanden (eine
   Gruppe war zu groß), bleibt es bei den Gruppen, auch bei nur zwei Blöcken wie unter
   `Serien_I`.

Es gibt nur **eine Stufe** von Gruppen. Unter einem Buchstaben stehen entweder die Einträge
oder die Blöcke dieses Buchstabens, nie Gruppen in Gruppen. Beispiel `temon`: Das „C“ wird
geteilt in „Ca – Co“, „Co – Cy“ usw., die übrigen Buchstaben bleiben einfache Gruppen.

## 5. Darstellung

```
▾ artist                          28.143
   ▸ #                     2       112
   ▾ A                    37     3.904
       ☐ Aamon                     151
       ☐ Abel Kaze                  42
       …
   ▸ B                    41     2.871
```

- Eine Gruppenzeile ist eingerückt wie die Einträge, die sie enthält. Sie hat dasselbe
  ▸/▾ wie ein Knoten, aber **kein Kästchen**: Eine Gruppe ist weder ein Tag noch ein Ordner.
  Daneben steht der Name der Gruppe in Fettschrift und gedämpft, dann die Zahl der Einträge.
  Rechts steht die Summe der Bilder, also dieselbe Zahl wie bei Knoten (`total`).
- Ein Klick auf die Zeile klappt die Gruppe auf oder zu. Es gibt **kein „alle auswählen“**
  für eine Gruppe.
- Barrierefreiheit: Die Zeile ist ein `button` mit `aria-expanded` und der Bezeichnung
  „Gruppe A unter artist, 37 Einträge“. Die Einträge stehen in einer eigenen `ul`.

## 6. Auf- und Zuklappen

- **Gruppen sind anfangs zu.** Das gilt auch im Tag-Baum, dessen Knoten heute anfangs offen
  sind. Das ist der Zweck: `artist` aufklappen zeigt 27 Zeilen statt 800.
- Der Zustand einer Gruppe wird unter dem Schlüssel `<Pfad der Ebene>#<key>` gespeichert.
  `key` ist der Buchstabe oder der Anfang des Blocks.
  - Ordner: in derselben Menge wie die offenen Ordner (`yamm.thumbnails.openFolders`).
  - Tags: Der Tag-Baum merkt sich seinen Zustand jetzt **wie der Ordnerbaum**, aber
    **je Katalog**, weil Tag-Pfade in jedem Katalog etwas anderes meinen. Der Schlüssel
    ist `yamm.thumbnails.tagTree.<Datenbank>` (`catalogs.active.database`), der Wert ist
    `{ closed: Tag-Pfade[], groups: Gruppen-Schlüssel[] }`. Knoten sind weiter anfangs
    offen, gemerkt werden also die zugeklappten Knoten. Gruppen sind anfangs zu, gemerkt
    werden die offenen. Gespeichert wird nach Pfad, nicht nach Id: Nach einem Umbenennen
    ist der Tag wieder offen, das ist harmlos. Wechselt man den Katalog und kehrt zurück,
    ist der alte Zustand wieder da.
  - Verschiebt ein neuer Eintrag die Blockgrenzen, ist ein Block eben wieder zu. Das ist
    harmlos.
- **Gewählte Einträge sind sichtbar.** Ist ein Ordner oder Tag im Filter gewählt oder
  ausgeschlossen, öffnet sich seine Gruppe, wie heute seine Eltern-Ordner. Das passiert einmal
  bei einer neuen Wahl. Klappt man die Gruppe danach selbst zu, zeigt die Gruppenzeile
  einen Punkt (●, sky für gewählt, rot für ausgeschlossen) mit Tooltip „2 gewählt“.

## 7. Schnellfilter

- **Solange gefiltert wird, gibt es keine Gruppen.** Die Treffer einer Ebene stehen flach
  untereinander, wie heute. Wer tippt, weiß, was er sucht, und Gruppen wären nur zusätzliche
  Klicks.
- Ausnahme: Hat eine Ebene auch gefiltert noch mindestens 40 Treffer, etwa beim Filter „a“,
  wird sie gruppiert, und **alle Gruppen sind offen**. Leert man den Filter, gilt wieder der
  gespeicherte Zustand.

## 8. Besonderheiten der Bäume

**Ordnerbaum**
- Gruppiert werden die Kinder eines Ordners, Schlüssel ist `label`. Eine zusammengezogene
  Kette `a/b` zählt unter „a“.
- Die oberste Ebene unter „Alle Ordner“ wird nach derselben Regel gruppiert.
- Die Kästchen der Duplikat-Auswahl (`choice`) bleiben an den Ordnern, Gruppen haben keine.

**Tag-Baum**
- Gruppiert werden die Kinder eines Tags, Schlüssel ist `name`.
- Bearbeiten (✎ ≈ ⤵ 🗑 ⊘) bleibt an den Tag-Zeilen. Nach Umbenennen, Zusammenführen oder
  Löschen bleibt die Gruppe offen, die gerade offen war. Steht der Tag danach unter einem
  anderen Buchstaben, ist er dort, und dessen Gruppe öffnet sich nicht von selbst.
- „+ Tag“ legt wie heute an. Der neue Tag ist, wenn gewählt, nach Abschnitt 6 sichtbar.

## 9. Umsetzung

- `letters.ts` (neu): `letterOf`, `LETTERS` und der Sortierschlüssel (`sortable`, dann
  exportiert), verschoben aus `artists.ts`, das sie von dort importiert. Kein Verhalten
  ändert sich.
- `treeGroups.ts` (neu): `groupEntries`, `GROUP_FROM`, `BLOCK_MAX`, die Präfixe der Blöcke.
  Rein, ohne React.
- `components/TreeGroup.tsx` (neu): die Gruppenzeile mit Punkt und Zahlen. Beide Bäume
  nutzen sie.
- `FolderTree.tsx` und `TagTree.tsx`: Beim Rendern einer Ebene wird `groupEntries` gefragt.
  Die Gruppen werden je Ebene mit `useMemo` aus Liste und Filter berechnet. Der Filter
  schaltet sie nach Abschnitt 7 ab.
- Leistung: 800 Einträge zu gruppieren ist ein Sortieren plus ein Durchlauf, also unter
  1 ms. Gerendert werden nur offene Gruppen. Der Baum wird dadurch kleiner, nicht größer.

## 10. Tests

- `treeGroups.test.ts` (node --test):
  - Unter 40 Einträgen wird nicht gruppiert.
  - Buchstaben und „#“, mit „the “, Akzenten, Ziffern und Kyrillisch.
  - Eine zu große Gruppe wird in Blöcke mit eindeutigen Präfixen geteilt, z. B. 194
    Einträge mit 150 × „commission_“.
  - Nur ein Buchstabe ergibt direkt Blöcke (100 × `S01_nnn`).
  - Weniger als 3 Gruppen ergibt `null`.
  - Blöcke sind höchstens 60 groß und möglichst gleich.
- `artists.test.ts` läuft unverändert weiter (Verschiebung nach `letters.ts`).
- E2E (`test_thumbnail_viewer_ui.py`):
  - 45 Tags unter `artist`: Aufklappen zeigt Gruppen statt Tags. Gruppe „B“ öffnen, Tag
    wählen, neu laden, und die Gruppe ist offen.
  - Filter „bo“ zeigt die Treffer flach.
  - Ordnerbaum mit 45 Unterordnern: dasselbe, plus der Zustand übersteht das Neuladen.
  - Tag-Baum: einen Knoten zuklappen, neu laden, er ist weiter zu.
  - Der gespeicherte Schlüssel enthält den Namen der Datenbank.

## 11. Nicht Teil davon

- Ein Artist-Feld in der Filterleiste (eigener späterer Schritt).
- Gruppen nach anderen Merkmalen (Anzahl Bilder, Datum) oder umschaltbare Sortierung der
  Bäume.
- Anheften im Baum. Angeheftet wird im Tab „Artists“.
- Virtualisierung der Bäume.
- Gruppen im Tag-Editor und in Auswahllisten (`datalist`) für Tags.

## 12. Entschieden (2026-12-17)

1. **Schwellen:** Gruppen ab 40 Kindern, Blöcke höchstens 60 Einträge.
2. **Filter:** Während des Filterns stehen die Treffer flach da. Erst ab 40 Treffern einer
   Ebene wird gruppiert, dann mit allen Gruppen offen (Abschnitt 7).
3. **Tag-Baum:** Er merkt sich seinen Zustand im `localStorage`, je Katalog (Abschnitt 6).
