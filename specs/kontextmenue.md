# Kontextmenü im Katalog

Stand 2026-12-17 (nach YAMM 0.95.0), umgesetzt; Ordneransicht nach 0.96.0 (Abschnitt 5). Wunsch: Häufige Aktionen für ausgewählte
Bilder direkt am Bild über die rechte Maustaste, ohne den Weg zur Auswahlleiste und in deren
Menüs.

## 1. Ausgangslage

Die Auswahlleiste unten im Katalog bündelt die Aktionen in den Menüs **Bearbeiten**,
**Ordnen** und **Dateien**. Ein Rechtsklick auf ein Bild öffnet bisher das Menü des
Browsers.

## 2. Umfang

Im **Katalog** (dieser Abschnitt) und in der **Ordneransicht** (Abschnitt 5). Das Menü
des Katalogs enthält:

| Abschnitt | Einträge |
|---|---|
| **Ordnen** | dieselben Einträge wie das Menü „Ordnen“ der Auswahlleiste: Zu Album …, Als Serie, Aus Serie lösen, Varianten, aufheben, Zu Paar verbinden; dazu **Zur Serie hinzufügen** bzw. **Serien zusammenführen**, wenn die Auswahl ein Bild einer Serie enthält (wie in der Auswahlleiste) |
| **Hochskalieren** | Bilder: Modell, Faktor und „⤢ Hochskalieren“ wie im Menü „Dateien“; Videos (Katalogtypen „KI-Bilder“ und „Digital Art“): „⤢ Videos hochskalieren …“ öffnet das Menü „Dateien“ der Auswahlleiste, das den Fortschritt zeigt |
| — | **⧉ Pfad kopieren** (voller Pfad, bei mehreren Bildern einer je Zeile; bei Dateien unter `/mnt/<Laufwerk>/` auch als **Windows-Pfad**; auch im Menü „Dateien“ der Auswahlleiste und in der Großansicht; gesperrt, solange nicht alle ausgewählten Bilder geladen sind) |
| — | **Aus Katalog entfernen** (Dateien bleiben, mit Rückfrage wie bisher) |

Es gelten dieselben Bedingungen wie in der Auswahlleiste. Was die Leiste gerade nicht
anbietet, fehlt auch im Kontextmenü: „Als Serie“ erst ab zwei Bildern, Hochskalieren nicht
bei mehr als `ID_CHUNK` Bildern oder ohne Upscaler.

## 3. Verhalten

- **Rechtsklick auf ein ausgewähltes Bild:** Das Menü gilt für die ganze Auswahl.
- **Rechtsklick auf ein nicht ausgewähltes Bild:** Zuerst wird nur dieses Bild ausgewählt,
  dann öffnet sich das Menü. So machen es Dateimanager.
- **Shift+Rechtsklick** öffnet weiter das Menü des Browsers.
- Das Menü steht am Mauszeiger. Wo es über den Fensterrand ragen würde, klappt es zur
  anderen Seite; ist auch dort kein Platz, liegt es am Rand.
- **Schließen:** ein Klick daneben, Escape, Scrollen, eine Änderung der Fenstergröße, ein
  Eintrag, nachdem er ausgeführt ist. Modell und Faktor beim Hochskalieren lassen es offen.
- Die Kopfzeile nennt, worauf das Menü wirkt („1 Bild“, „3 Bilder“).
- Die Aktionen sind dieselben Funktionen wie in der Auswahlleiste: Stapel, „Ganze Stapel“,
  Rückgängig und die Meldungen verhalten sich gleich.

## 4. Umsetzung

Nur Frontend, nichts Neues in der Datenbank oder der API.

- `components/ArrangeEntries.tsx`: die Einträge von „Ordnen“, von Auswahlleiste und
  Kontextmenü gemeinsam genutzt.
- `components/ContextMenu.tsx`: das Menü an einer Stelle des Fensters; die Platzierung
  rechnet `contextMenu.ts` (`placeMenu`, mit Test).
- `components/SelectionMenu.tsx`: der Inhalt für die ausgewählten Bilder.
- `CatalogTile`: `onContextMenu` an der Kachel; `CatalogView` wählt aus und öffnet das Menü.
- `ActionMenu` lässt sich von außen öffnen (`openRequest`), für das Video-Hochskalieren.
  Eine Anforderung, mit der eine Komponente neu aufgebaut wird, läuft nie (`useRequest`):
  sonst öffnete die Auswahlleiste nach dem Leeren der Auswahl „Dateien“ von selbst
  (Fehler in 0.96.0).

## 5. Ordneransicht

Zwei Menüs, nur Frontend:

| Rechtsklick auf | Menü | Einträge |
|---|---|---|
| einen Ordner im Ordnerbaum | **des Ordners**; der Ordner wird dabei geöffnet | + Neuer Ordner …, ✎ Umbenennen …, ➜ Verschieben …, In Katalog aufnehmen, ▤ Ordner als Serie (mit Katalogbildern), ⊖ Aus Katalog entfernen …, 🗑 Ordner löschen … |
| die freie Fläche der Ordneransicht | **des Ordners** (des geöffneten) | wie oben |
| ein Bild | **der Auswahl**; ein Bild außerhalb wird zuerst allein ausgewählt | ⤢ Öffnen (ein Bild), ➜ Verschieben …, ⧉ Pfad kopieren, Alle auswählen, Auswahl aufheben |

- Medienordner (`<Media> Root`) werden weder umbenannt, verschoben, entfernt noch gelöscht:
  diese Einträge fehlen dort, wie die Knöpfe gesperrt sind. Mit Dateischutz ist „Ordner
  löschen“ gesperrt.
- Die Einträge des Ordners drücken die Knöpfe der Leiste der Ordneransicht (`request`
  an `FolderImport`, `FolderSeries`, `FolderRemove`, `FolderDelete`): Rückfragen,
  Fortschritt und Meldung sind dieselben, „Unterordner“ und „je Unterordner eine Serie“
  gelten wie dort eingestellt.
- Einzelne Bilddateien umbenennen oder löschen bietet die Ordneransicht nicht (das Backend
  kann nur ganze Ordner umbenennen; Bilder löscht der Katalog).
- Felder und Dialoge behalten das Menü des Browsers; Shift+Rechtsklick ebenso.
- `components/folderView/FolderMenus.tsx` (`FolderMenu`, `FilesMenu`); der Ordnerbaum
  (`DirectoryPicker`, `@yamm/ui`) meldet den Rechtsklick über `onContextMenu`.

### 5.1 Ordnerbaum des Katalogs (seit 2026-12-20)

Ein Rechtsklick auf einen Ordner unter „Katalog-Ordner“ (Seitenleiste des Katalogs) öffnet
das Menü des Ordners (`components/CatalogFolderMenu.tsx`); der Filter ändert sich dabei
nicht:

| Eintrag | Wirkung |
|---|---|
| Nur diesen Ordner zeigen | wie ein Klick auf den Ordner (gesperrt, wenn er schon gefiltert ist) |
| 📂 In der Ordneransicht öffnen | Tab „Ordner“ auf diesem Ordner |
| + Neuer Ordner …, ✎ Umbenennen …, ➜ Verschieben … | öffnen die Ordneransicht auf dem Ordner und starten dort den Befehl (`commandRequest` an `FolderView`, einmal); mit Dateischutz gesperrt |
| ▤ Ordner als Serie, ▤ Je Unterordner eine Serie | wie „📁 Ordner ▾“ im Katalog (`useFolderSeries`) |
| ≠ Keine Duplikate untereinander / aufheben | Varianten-Ordner (`specs/varianten.md`) |
| ⊖ Aus Katalog entfernen …, 🗑 Ordner löschen … | wie „📁 Ordner ▾“ (`useFolderRemove`, `useFolderDelete`); mit Dateischutz ist Löschen gesperrt |

- Meldungen und der Fortschritt einer Löschung stehen unter dem Ordnerbaum.
- Shift+Rechtsklick behält das Menü des Browsers.

## 6. Sortierung in der Filterleiste

Die Sortierung des Katalogs steht als Knopfreihe am Ende der ersten Zeile der Filterleiste
(„Neueste | Älteste | ★ Beste | Name“, im Album zuerst „Album“): ein Klick statt Auswahlfeld
über dem Raster, das dort entfällt. Während der Inhaltssuche ist sie gesperrt (die
passendsten Bilder zuerst). `filterBar/SortButtons.tsx`; der Duplikat-Tab behält das
Auswahlfeld.
