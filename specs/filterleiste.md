# Filterleiste und Orientierung

Stand 2027-01-01. Wunsch: Die Filterleiste ordnen (Textfelder, Prompt-Filter und
Dateifilter je in einem Block) und auf den Kacheln die Orientierung zeigen.

## 1. Eine Zeile

Sterne · Farben · Suchfeld · **Prompt ▾** · **Datei ▾** · **Aufnahme ▾** · Sortierung.
Der aufklappbare Bereich „Filter ▾“ entfällt. Die Menüs öffnen sich über den Bildern, das
Raster verschiebt sich nicht. Gilt für alle Katalogtypen; der Duplikat-Tab nutzt dieselbe
Leiste.

| Menü | Inhalt | Wann |
|---|---|---|
| Prompt | mit/ohne Prompt, ⇄ Alternative (`captioner`), ≠ Varianten, Generator | `prompts` |
| Datei | Art, Endung, Zustand, Fehlende, Abgelehnte, Größe, Datum | immer |
| Aufnahme | Kamera, Objektiv, Brennweite, Blende, ISO, Belichtung | `exif_filters` und Werte vorhanden |

- „≠ Varianten“ steht in Katalogen ohne Prompts im Menü „Datei“.
- Die Zahl am Knopf nennt die im Menü gesetzten Filter (`menuCounts`). Eine Auswahl, die
  nichts filtert, ist grau, eine wirksame blau.
- Klick daneben und Esc schließen das Menü. Esc hebt dabei die Bildauswahl nicht auf, und
  ein getippter, noch nicht bestätigter Wert wird übernommen.

## 2. Ein Suchfeld

Vor dem Feld steht, worin gesucht wird: „Name / Text“, „Bildinhalt“, „Prompt“ oder „Artist,
Werk, Figur“, je nach Katalog. Alle Suchen gelten zusammen: Wechselt man die Art, bleibt der
bisherige Text als Chip bestehen (`searchChips`). Der Browser merkt sich die letzte Art.

## 3. Chips

Alles Gesetzte steht einzeln löschbar unter der Zeile, am Ende „zurücksetzen“. Ohne
gesetzten Filter entfällt die Zeile.

## 4. Orientierung

Ein kleiner Rahmen in der Form des Bildes steht vor den Maßen, im Katalog und in der
Ordneransicht; der Tooltip nennt Hochformat, Querformat oder Quadratisch. Seiten, die sich
um höchstens 5 % unterscheiden, gelten als quadratisch (`orientation.ts`). Nur „KI-Bilder“
und „Gemischt“ (`Feature.ORIENTATION`). Einen Filter danach gibt es nicht.
