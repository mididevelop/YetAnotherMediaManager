# Große Dateien finden

Stand 2026-12-27. Umgesetzt. Wunsch: über die Dateigröße schnell Dateien finden, die
vielleicht gelöscht werden können.

## 1. Entscheidung

Kein eigener Tab, sondern Filter und Sortierung im Katalog: Auswahl, Lightbox, Bewerten und
Löschen (Papierkorb mit Begleitdateien) sind dort schon da, und die Größe lässt sich mit
jedem anderen Filter verbinden (nur Videos, ein Ordner, ein Artist, abgelehnte).

## 2. Oberfläche

- **Sortierung „Größte“** (`order=size`): größte Dateien zuerst, nicht gemessene am Ende.
- **„Datei ▾“ → „Größe“** von–bis: ohne Einheit in MB, sonst `500 KB`, `1,5 GB`
  (1 KB = 1024 Bytes, wie überall in YAMM; `fileSize.ts`). Beide Grenzen zählen mit.
- **Summe über dem Raster:** Größe aller Dateien, die der Filter zeigt. „mind.“ davor, solange
  Bilder darunter noch nicht gemessen sind.
- Gestapelte Serien zählen mit dem gezeigten Bild; „Serien einzeln“ zeigt alle.

## 3. Speicherung (`sizes.py`)

- `catalog_images.file_size bigint NULL`: Bytes der Datei `path`. `NULL` heißt nie gemessen.
- Geschrieben wird sie beim Import und von allem, was die Datei eines Bildes ersetzt
  (`refresh_sizes`): Hochskalieren und Original zurückholen, abspielbare MP4, PSD → JPEG,
  Reparieren, RAW+JPEG-Paare bilden und trennen. Umbenennen und Verschieben ändern sie nicht.
- Der Katalog zeigt die gespeicherte Größe; nur noch nicht gemessene Dateien und das JPEG
  eines RAW+JPEG-Paars werden beim Laden einer Seite auf dem Laufwerk nachgesehen.
- „Katalog prüfen“ vergleicht jede Datei und korrigiert, was außerhalb von YAMM geändert wurde.
- Bilder von vor der Spalte misst der Job `size-check` („Dateigrößen einlesen“), sobald ihr
  Katalog geöffnet wird. Er liest nur die Dateigrößen, lässt sich abbrechen und läuft beim
  nächsten Öffnen weiter. Als fehlend markierte Bilder übergeht er.

## 4. Nicht Teil davon

- Das JPEG eines RAW+JPEG-Paars und das Original eines hochskalierten Bildes zählen nicht mit.
- Eine Übersicht der Größen je Ordner.
