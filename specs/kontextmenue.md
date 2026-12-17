# Kontextmenü im Katalog

Stand 2026-12-17 (nach YAMM 0.95.0), umgesetzt. Wunsch: Häufige Aktionen für ausgewählte
Bilder direkt am Bild über die rechte Maustaste, ohne den Weg zur Auswahlleiste und in deren
Menüs.

## 1. Ausgangslage

Die Auswahlleiste unten im Katalog bündelt die Aktionen in den Menüs **Bearbeiten**,
**Ordnen** und **Dateien**. Ein Rechtsklick auf ein Bild öffnet bisher das Menü des
Browsers.

## 2. Umfang

Zuerst nur im **Katalog**. Die Ordneransicht folgt vielleicht später. Das Menü enthält:

| Abschnitt | Einträge |
|---|---|
| **Ordnen** | dieselben Einträge wie das Menü „Ordnen“ der Auswahlleiste: Zu Album …, Als Serie, Aus Serie lösen, Varianten, aufheben, Zu Paar verbinden; dazu **Zur Serie hinzufügen** bzw. **Serien zusammenführen**, wenn die Auswahl ein Bild einer Serie enthält (wie in der Auswahlleiste) |
| **Hochskalieren** | Bilder: Modell, Faktor und „⤢ Hochskalieren“ wie im Menü „Dateien“; Videos (Katalogtyp „Digital Art“): „⤢ Videos hochskalieren …“ öffnet das Menü „Dateien“ der Auswahlleiste, das den Fortschritt zeigt |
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
