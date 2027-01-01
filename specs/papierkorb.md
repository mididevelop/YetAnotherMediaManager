# Papierkorb leeren

Stand 2027-01-01, umgesetzt. Wunsch: YAMM verschiebt gelöschte Dateien nur in den
Papierkorb (`TrashDir/<Datum>/…`), gelöscht hat dort bisher niemand.

## Verhalten

- **Automatisch, ab Werk aus:** Ist die Option an, löscht der Server Tagesordner, die älter
  als `keep_days` Tage sind (Vorgabe 30), höchstens einmal am Tag. Geprüft wird beim Start
  und alle 10 Minuten. Das Alter steht im Ordnernamen: Verschobene Dateien behalten ihre
  alte Änderungszeit.
- **Von Hand:** ⚙ → „🗑 Papierkorb …“ zeigt die Tagesordner mit Dateien und Größe und
  löscht nach Rückfrage alles, was älter als die Frist ist, oder den ganzen Papierkorb.
  Geschickt werden die Namen der angezeigten Ordner (`POST /api/trash/empty`).
- **Statusseite:** Zeile „Papierkorb“ mit Größe, Dateien, Alter und Regel.
- Der Papierkorb gehört zur Installation, nicht zu einem Katalog. Die Option steht deshalb
  in `var/trash.json` (wie `var/backup.json`), der Auftrag `trash_empty` läuft auf der
  Warteschlange „Wartung“ und lässt sich abbrechen.
- Config (Vorgaben, bis im Dialog gespeichert wurde): `<Trash> AutoDelete` (`false`),
  `KeepDays` (`30`), `StateFile`.

## Was nie gelöscht wird

- Alles, was nicht `JJJJ-MM-TT` oder `JJJJ-MM-TT_n` heißt, und Verknüpfungen; einer
  Verknüpfung im Tagesordner wird nicht gefolgt.
- Liegt ein Medienordner (`<Media> Root`) im Papierkorb oder ist er es selbst, löscht YAMM
  dort nichts: Fotosammlungen haben oft eigene Ordner nach Datum.
- Ein Tagesordner, in dem ein Bild irgendeines Katalogs liegt, bleibt. Lässt sich ein
  Katalog nicht lesen, bricht der Auftrag ab.
- Ist `var/trash.json` nicht lesbar, ist die Automatik aus.

Dateien, die sich nicht löschen lassen, bleiben mit ihrem Ordner und stehen im Ergebnis.

## Code

`shared/trash.py` (ohne Datenbank), `thumbnail_viewer/trash_api.py` (`/api/trash`),
`TrashDialog.tsx`.
