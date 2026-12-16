# Reparieren: abgeschnittene Dateien neu schreiben

Stand 2026-12-16 (nach YAMM 0.90.1), umgesetzt. Wunsch: „Könnte man die beschädigten Bilder
nicht automatisch reparieren, z.B. neu schreiben“ – vereinbart als Aktion für ausgewählte
Bilder, nicht automatisch.

## Warum nicht automatisch

Die fehlenden Daten kommen nicht zurück. Neu schreiben macht die Datei für jedes Programm
lesbar, versteckt aber den Schaden: die Prüfung findet das Bild danach nicht mehr als
„beschädigt“. Ein JPEG wird dabei neu kodiert. Das entscheidet der Benutzer je Auswahl.

## Was repariert wird

- Nur Bilder mit `file_damage = truncated` (Datei endet zu früh), nur JPEG und PNG; andere
  Bilder der Auswahl werden übersprungen. Unlesbare Dateien (`unreadable`) und abgeschnittene
  WebP (Pillow liest sie gar nicht) bleiben, wie sie sind.
- Eine Datei, die sich inzwischen streng lesen lässt, verliert nur die Markierung.

## Zwei Arten (`mode`)

| Art | Ergebnis |
| --- | --- |
| `crop` (Zuschneiden, Vorgabe) | Der gefüllte Streifen unten wird abgeschnitten; das Bild wird kleiner und zeigt nur, was die Datei enthält. |
| `rewrite` (Nur neu schreiben) | Gleiche Größe; der fehlende Teil bleibt grau (JPEG, 128) bzw. schwarz/transparent (PNG, 0). |

Den Streifen findet `complete_height` (`shared/repair.py`): Füllfarbe ist das Pixel unten
rechts, die gleichfarbigen Zeilen unten werden per Bisektion gefunden (Bandextrema). Bei JPEG
fällt zusätzlich die Blockzeile (MCU, 8 × größter vertikaler Abtastfaktor) weg, in der die
Datei endete, wenn ihr rechter Teil gefüllt ist; bei PNG die angefangene Zeile. Ein
progressives JPEG hat keinen Streifen (ganzes Bild unscharf): Zuschneiden wird mit
„nur neu schreiben möglich“ abgelehnt.

## Ablauf je Datei (`repairing.py`)

1. Ergebnis in `.<name>.repair.tmp` daneben schreiben und streng prüfen.
   Übernommen werden EXIF, ICC-Profil, XMP, Kommentar, dpi und PNG-Textblöcke (Prompt);
   ein neu geschriebenes JPEG behält seine Quantisierungstabellen (`quality="keep"`), ein
   zugeschnittenes wird mit Qualität 95 und seiner Farbunterabtastung gespeichert.
2. Alte Datei in den Papierkorb (nur sie, die Sidecars gehören zur reparierten Datei),
   reparierte Datei an ihren Platz (`os.replace`); schlägt das fehl, kommt die alte zurück.
3. Katalog: neue Maße, Markierung weg, Zeile in den Notizen („Repariert am …“). Bei
   zugeschnittenen Bildern werden CNN- und SigLIP-Embeddings gelöscht und die Analyse
   eingereiht.

Die neue Änderungszeit erneuert die Vorschaubilder; die Adressen von Vorschau und Datei
tragen Name und Größe der Datei (`fileKey`), damit der Browser neu lädt.

## Oberfläche und Grenzen

- Auswahlleiste → **Dateien** → „✚ Reparieren (n)“, sichtbar, sobald ein abgeschnittenes
  Bild ausgewählt ist; Dialog mit beiden Arten, Ergebnis und Fehlern je Datei.
- Katalog-Job `file-repair` (`POST /api/files/repair`), wird nach einem Neustart nicht
  wiederholt. Abgelehnt bei Dateischutz und während Hochskalierungen laufen.
- Nicht rückgängig zu machen (Dateiaktion); die alte Datei liegt im Papierkorb.
