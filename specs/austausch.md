# Bilder austauschen (Zip-Export und -Import)

Stand 2026-12-18 (YAMM 0.99.0). Wunsch: ausgewählte Bilder mit ihren Sidecar-Dateien in ein
Zip packen und auf einer anderen YAMM-Installation wieder einspielen, mit Tags, Bewertung,
Farblabels und Texten.

## 1. Ausgangslage

- `exporting.py` schreibt die Katalogdaten schon als JSON (`image_record`, `prompt_record`,
  `original_record`), aber ohne Dateien.
- `removal.py` kennt die Sidecars eines Bildes (`sidecars_of`: `a.jpg.xmp`, `a.xmp`,
  `a.json`, `a.info.json`; `set_sidecars`: Prompt-JSON im `mdata`-Ordner eines
  Export-Sets) und die Prompt-Datei eines Bildes (`Prompt.source_path`).
- `import_folder(..., files=[…])` nimmt einzelne Dateien auf, liest dabei XMP-Sidecars
  und die Prompt-JSON ihrer Ordner (Export-Sets eingeschlossen) und paart RAW+JPEG.
- Der Hotfolder entpackt fremde Zip-Formate (`specs/zip.md`). Das Austauschformat ist ein
  eigenes, YAMM-eigenes Format und kein Hotfolder-Format.

## 2. Archivformat `yamm-exchange` (Version 1)

```
yamm-exchange.json        Manifest (Katalogdaten aller Bilder)
files/<relativer Pfad>    Bilddateien, RAW-Begleit-JPEGs, Originale, Sidecars
```

- Die Pfade unter `files/` sind relativ zum tiefsten gemeinsamen Ordner aller Dateien.
  Bilder eines Ordners liegen also direkt unter `files/`, Bilder mehrerer Ordner behalten
  ihre Unterordner, ein Export-Set behält `img/` und `mdata/`.
- Bilder und Videos werden ungepackt gespeichert (`ZIP_STORED`, sie sind schon
  komprimiert), Sidecars gepackt. ZIP64 ist immer an.
- Das Manifest ist der JSON-Export (`image_record`) mit einem Block `archive` je Bild:

```json
{
  "format": "yamm-exchange", "version": 1,
  "exported_at": "2026-12-18T10:00:00+00:00", "yamm_version": "0.99.0",
  "catalog": "privat", "count": 2, "bytes": 1234567,
  "images": [
    { "…": "wie im JSON-Export",
      "archive": {
        "file": "07_katzen/a.jpg", "size": 123, "sha256": "…",
        "companion": null, "original": null,
        "sidecars": ["07_katzen/a.jpg.xmp", "07_katzen/a.json"]
      } }
  ]
}
```

- Eine Sidecar-Datei, die zu mehreren Bildern gehört (dieselbe Prompt-JSON), steht einmal
  im Archiv und bei jedem dieser Bilder in `sidecars`.

## 3. Export

- **Start:** in der Auswahlleiste unter „Dateien ▾“ der Eintrag „📦 Als Zip mit Dateien …“
  (Stapel zählen mit „Ganze Stapel“ als alle ihre Bilder). Ein kleiner Dialog nennt die
  Zahl der Bilder und bietet „Originale hochskalierter Bilder mitnehmen“ (aus) an.
  Derselbe Eintrag im ⚙-Menü der Katalogansicht packt alle Bilder des aktuellen Filters
  (umgesetzt 2026-12-18, YAMM 0.100.0+).
- Während gepackt wird, bleibt der Dialog offen (nur „Abbrechen“), denn der Download
  braucht ihn.
- **Job** `zip-export` auf der Katalog-Queue (wartet auf Importe und Verschiebungen). Er
  schreibt nach `<CacheDir>/exchange/yamm-<katalog>-<zeit>.zip(.part)`. Fehlende Dateien
  (`missing`) werden übersprungen und gezählt. Abbrechen löscht die `.part`-Datei.
- **Mitgenommen** werden je Bild: die Datei, die der Katalog zeigt; das JPEG eines
  RAW+JPEG-Paares; auf Wunsch das Original eines hochskalierten Bildes; die XMP-Sidecars
  und Prompt-JSON dieser Dateien (so wie das Löschen sie findet) und die Prompt-Datei des
  verknüpften Prompts.
- **Download:** Ist der Job fertig, lädt der Browser die Datei über
  `GET /api/exchange/export/{job}/file`. Exporte älter als ein Tag löscht der nächste
  Export.
- Mit Dateischutz geht der Export auch (er liest nur).

## 4. Import

- **Start:** in der Ordneransicht neben „In Katalog aufnehmen“ der Knopf
  „📦 Zip importieren …“. Ziel ist der gerade gezeigte Ordner.
- **Hochladen:** `POST /api/exchange/uploads?name=a.zip` mit der Datei als Rumpf (kein
  Multipart, damit große Archive nicht im Speicher landen). Der Server legt sie unter
  `<CacheDir>/exchange/uploads/` ab, prüft das Manifest und antwortet mit einer Übersicht
  (Bilder, Größe, Quellkatalog, Exportzeit). Uploads älter als ein Tag löscht der nächste
  Upload.
- **Dialog:** Übersicht, Ziel „`<Ordner>/<Zip-Name>`“ mit „in eigenen Unterordner“ (an),
  „Importieren“ startet den Job `zip-import` auf der Katalog-Queue.
- **Ablauf des Jobs:**
  1. Manifest lesen und prüfen; jeder Name muss unter `files/` liegen, relativ sein und
     darf kein `..` enthalten; Symlinks werden abgelehnt. Der freie Platz muss reichen.
  2. **Entpacken** nach `<Ziel>/<relativer Pfad>`. Es wird **nie überschrieben**:
     - Liegt dort schon dieselbe Datei (gleiche Größe und CRC), wird sie weiterbenutzt.
     - Liegt dort eine andere Datei, bekommt das Bild mit allen Dateien seines Namens
       (Sidecars, Begleit-JPEG, Original) einen freien Namen `a-001.jpg`, `a-001.jpg.xmp`,
       `a-001.json`.
     - Die Änderungszeit der Dateien kommt aus dem Archiv.
     - Abbruch oder Fehler beim Entpacken entfernt die in diesem Lauf geschriebenen Dateien.
  3. **Aufnehmen** mit `import_folder(files=…)` (Prompts nur bei Katalogtypen mit Prompts,
     RAW nur mit `raw`). Hat der Zielkatalog keine RAW-Dateien, wird das Begleit-JPEG eines
     Paares das Katalogbild.
  4. **Katalogdaten übernehmen** (Manifest geht vor XMP):
     - neue Katalogbilder: Bewertung, Abgelehnt, Farblabels, Texte, Aufnahmezeit,
       Kameradaten (wo vorhanden) und genau die Tags des Manifests (fehlende Tags werden
       mit ihrem ganzen Pfad angelegt); ein mitgenommenes Original wird `original_*`;
     - Bilder, die schon im Katalog waren (dieselbe Datei lag schon da): nur ergänzen –
       Tags dazu, Farblabels dazu, Bewertung und Texte nur wo leer.
  5. Danach wie beim Ordnerimport: Prüfung und Vorschaubilder (`queue_maintenance`),
     Analyse (`queue_analysis`), Namen (bei `name_tags`).
- Das Ergebnis zählt neue Bilder, ergänzte Bilder, umbenannte Bilder, weiterbenutzte
  Dateien, übergangene (RAW/Video ohne Extra) und Fehler.
- Der Upload wird nach einem erfolgreichen Import gelöscht, nach einem Fehler bleibt er
  bis zum Aufräumen (ein neuer Versuch braucht ihn nicht neu hochzuladen).
- **Dateischutz:** Der Import geht auch dort, denn er legt nur neue Dateien an und ändert
  keine vorhandene.
- Der Import ist nicht rückgängig zu machen (Dateiaktion); entfernen geht wie immer.

## 5. Kommandozeile `yamm-exchange`

```
yamm-exchange export ARCHIV.zip (--ids 1,2,3 | --folder ORDNER [-r] | --tag T …) [--originals]
yamm-exchange import ARCHIV.zip ZIELORDNER
```

Beide mit `--catalog`. Der Import über die Kommandozeile stößt keine Analyse an
(`yamm-analyse`), und er braucht keinen Upload (große Archive über eine Freigabe).

## 6. API

| Methode | Pfad | Wirkung |
|---|---|---|
| `POST` | `/api/exchange/export` | Job `zip-export` (`ExportRequest` + `originals`) |
| `GET` | `/api/exchange/export/{job}/file` | das fertige Zip |
| `POST` | `/api/exchange/uploads?name=` | Zip hochladen, Übersicht |
| `POST` | `/api/exchange/import` | Job `zip-import` (`upload`, `folder`, `subfolder`) |

Fortschritt und Ergebnis laufen über `/api/catalog/jobs` (`useJob`).

## 7. Nicht Teil davon (vorerst)

- Serien, Alben, Varianten-Gruppen, Prompt-Vorschläge, Namensregeln, Embeddings (die
  Analyse rechnet sie neu).
- Ein Zip aus der Ordneransicht (auf dem Server) importieren; dafür gibt es die
  Kommandozeile.
- Austausch-Zips im Hotfolder.
- Rückgängig.

## 8. Umsetzung

1. ✓ `exchange.py`: Packen (Plan, Zip, Manifest) und Einspielen (Prüfen, Entpacken mit
   freien Namen, Aufnehmen, Katalogdaten), mit Tests.
2. ✓ `exchange_api.py`: Export-Job und Download, Upload, Import-Job.
3. ✓ `exchange_cli.py`: `yamm-exchange`.
4. ✓ Frontend: Eintrag im Export-Menü mit Dialog, Knopf und Dialog in der Ordneransicht,
   Job-Namen in der Jobs-Übersicht.
5. ✓ README, CHANGELOG.
