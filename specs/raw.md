# RAW-Dateien

Stand 2026-11-27 (YAMM 0.61.0 mit den Schritten 1–4 aus `specs/katalogtyp.md`). Wunsch:
Kamera-RAWs (CR2, NEF, ARW, …) wie andere Bilder im Katalog führen: mit Vorschau, Lightbox,
EXIF-Daten, Bewertung und Tags, ohne sie zu entwickeln. Fotografiert die Kamera RAW+JPEG,
soll daraus **ein** Katalogeintrag werden. Diese Spezifikation setzt Schritt 5 von
`specs/katalogtyp.md` um. Dort ist festgelegt, dass `raw` eine Funktion der Typen `photo`
und `mixed` ist.

## 1. Ausgangslage

- `shared/files.py` kennt RAW-Endungen nicht. `iter_media` übergeht RAW-Dateien, also
  nehmen weder der Ordner-Import noch die Ordnerüberwachung sie auf.
- Der Darktable-Import übernimmt dagegen alle Bilder der Bibliothek, also auch RAWs. Sie
  landen als `media_type = 'image'`. Pillow kann sie nicht lesen, deshalb schlägt die
  Vorschau fehl und die Prüfung meldet sie als beschädigt (`unreadable`). Kamera und
  Belichtung haben sie trotzdem, weil diese Werte aus Darktable kommen.
- Hat Darktable RAW und JPEG gruppiert (`images.group_id`), kommen beide als getrennte
  Einträge an.
- Vorschaubilder, Darstellungskopien (PSD, TIFF), die Prüfung (`image_check.py`), die
  Analyse und der Captioner öffnen Bilder direkt mit Pillow.
- XMP-Sidecars heißen bereits `bild.ext.xmp` (`xmp.sidecar_path`). Beim Schreiben wird in
  eine vorhandene Datei gemischt, z. B. in Darktables Sidecar mit der Bearbeitungshistorie.
  Dabei ändert YAMM nur seine eigenen Felder.
- Varianten gibt es schon: `drop_variants` in `export_sets.py` lässt von gleichnamigen
  PNG/WebP-Dateien eines Export-Sets nur eine in den Katalog. Diese Regel gilt aber nur
  innerhalb von Export-Sets und passt nicht für RAW+JPEG.

## 2. Ziel

- Gängige RAW-Formate sind Mediendateien vom Typ Bild, allerdings nur in Katalogen mit der
  Funktion `raw` und nur mit dem Extra `raw`.
- **Vorschau** ist das in die RAW-Datei eingebettete JPEG. Fehlt es oder ist es zu klein,
  wird die RAW-Datei verkleinert entwickelt.
- **Lightbox:** Die Lightbox bekommt eine Darstellungskopie wie bei PSD und TIFF.
- **EXIF:** Kamera, Objektiv, Belichtung und Aufnahmedatum werden aus der RAW-Datei
  gelesen. Die EXIF-Filter aus Schritt 4 wirken dann ohne Zusatzarbeit.
- **RAW+JPEG** liegen mit gleichem Namen im selben Ordner und ergeben einen Eintrag. Die
  RAW-Datei führt, das JPEG ist ihr **Begleitbild**. Es dient als schnellere und von der
  Kamera entwickelte Ansicht und wandert bei jeder Dateioperation mit.
- **XMP-Sidecars nach Darktable-Art:** Der Sidecar heißt `bild.NEF.xmp`. Liegt dort schon
  Darktables Sidecar, mischt YAMM nur seine Felder hinein und lässt die Historie stehen.
- **Kein Entwickeln:** YAMM bearbeitet keine RAW-Dateien und schreibt nie in sie hinein.

## 3. Formate

`shared/files.py` bekommt `RAW_SUFFIXES` und `is_raw(path)`. Die Liste umfasst:

| Hersteller | Endungen |
|---|---|
| Canon | `.cr2`, `.cr3`, `.crw` |
| Nikon | `.nef`, `.nrw` |
| Sony | `.arw`, `.srf`, `.sr2` |
| Fujifilm | `.raf` |
| Olympus/OM System | `.orf` |
| Panasonic, Leica | `.rw2`, `.rwl` |
| Pentax | `.pef` |
| Samsung | `.srw` |
| Adobe und viele Hersteller | `.dng` |
| Hasselblad, Phase One | `.3fr`, `.fff`, `.iiq` |

Danach gilt:

- `is_media` berücksichtigt `RAW_SUFFIXES` nur, wenn der Aufrufer RAW zulässt (Abschnitt
  6).
- `RENDERED_SUFFIXES` umfasst die RAW-Endungen: Browser zeigen RAW nicht, die Lightbox
  bekommt eine Darstellungskopie.
- `UPSCALABLE_SUFFIXES` enthält keine RAW-Endungen (Abschnitt 9).

## 4. Extra `raw` und `shared/raw.py`

**Extra** in `pyproject.toml`:

```toml
# Camera RAW files: embedded preview, development as fallback (LibRaw), EXIF data.
raw = [
    "rawpy>=0.25",
    "exifread>=3.3",
]
```

- `rawpy` (LibRaw) liefert das eingebettete Vorschaubild (`extract_thumb`), die Maße und die
  Drehung (`sizes.flip`). Fehlt ein brauchbares Vorschaubild, entwickelt es verkleinert
  (`postprocess(half_size=True, use_camera_wb=True)`).
- `exifread` liest Hersteller, Modell, Objektiv, Belichtungszeit, Blende, ISO, Brennweite
  und Aufnahmedatum. Das braucht es, weil `rawpy` diese Werte nicht verlässlich ausgibt.
- Fehlt das Extra, verhält sich YAMM wie bei Videos ohne `video`. RAW-Dateien werden nicht
  importiert, und das Log erklärt es einmal je Import (`RAW_MISSING`). `/api/catalog/stats`
  meldet `raw: false`, die Statusseite zeigt einen Hinweis.

**`src/yamm/shared/raw.py`** (neu, wie `video.py` und `pdf.py`):

```python
RAW_MISSING: Final = "RAW files need the raw extra: uv sync --extra raw"
#: an embedded preview at least this long (longest side) is used for the display copy
MIN_DISPLAY_PREVIEW: Final = 2048


def raw_installed() -> bool: ...


@dataclass(frozen=True, slots=True)
class RawInfo:
    width: int            # of the developed picture, upright
    height: int
    taken_at: datetime | None
    camera: dict[str, object]   # same keys as exif.exif_camera


def read_raw(path: Path) -> RawInfo: ...


@contextmanager
def raw_picture(path: Path, min_size: int = 0) -> Iterator[Image.Image]:
    """Yield the embedded preview (upright) or, if none is at least ``min_size``
    long, the picture developed at half size."""
```

**Gemeinsamer Einstieg:** `shared/thumbnails.py`, `image_check.py`, die Analyse
(Duplikate, semantische Suche) und der Captioner öffnen Bilder künftig über
`open_picture(path)` aus `shared/media.py`. Diese Funktion verteilt auf Pillow, `raw_picture`,
`poster_frame` oder `first_page`. So muss keine dieser Stellen RAW-Dateien selbst kennen.

## 5. Datenmodell

**Migration `raw_companion`:**

- `catalog_images.companion_path text NULL` nimmt das Begleitbild auf, also den Pfad des
  JPEGs zu einer RAW-Datei. Es gibt einen eindeutigen Index darauf, `WHERE companion_path IS
  NOT NULL`.
- `catalog_images.companion_size bigint NULL` hält die Dateigröße des Begleitbilds für die
  Anzeige, wie `file_size`.

`media_type` bleibt `'image'`. Ob ein Eintrag ein RAW ist, ergibt sich aus der Endung von
`path` (`is_raw`). Eine zusätzliche Spalte könnte nur auseinanderlaufen.

Einträge, die der Darktable-Import schon als RAW angelegt hat, brauchen keine Migration. Sie
werden lesbar, sobald das Extra da ist und der Katalogtyp `raw` hat. Die nächste
Katalogprüfung löscht dann ihre Markierung `unreadable`.

## 6. Import

**Wann RAW eine Mediendatei ist:** RAW-Dateien zählen als Mediendateien, wenn der Katalog
die Funktion `raw` hat **und** `raw_installed()`. Der Ordner-Import, die Ordnerüberwachung
und die Ordneransicht bekommen dafür einen Parameter `raw: bool`, genauso wie
`prompts` in Schritt 2 von `katalogtyp.md`.

**Paare bilden** (`shared/raw.py: pair_companions(files)`):

- Ein Paar sind eine RAW-Datei und ein JPEG (`.jpg`, `.jpeg`) im selben Ordner mit gleichem
  Namen, ohne Rücksicht auf Groß- und Kleinschreibung: `IMG_0042.CR3` und `IMG_0042.JPG`.
- Gibt es zu einem Namen mehrere RAW-Dateien oder mehrere JPEGs, wird kein Paar gebildet.
  Alle Dateien werden einzeln importiert, und das Log nennt den Fall.
- Das JPEG eines Paars wird kein eigener Eintrag. Es steht im Eintrag der RAW-Datei als
  `companion_path`.

**Ist das JPEG schon im Katalog** (es wurde vor der RAW-Datei importiert), wird kein zweiter
Eintrag angelegt:

- Der vorhandene Eintrag wird zum Paar. `path` zeigt dann auf die RAW-Datei,
  `companion_path` auf das JPEG.
- Bewertung, Tags, Felder, Serien und Sammlungen bleiben erhalten. Die Pfade werden mit
  demselben Code wie `yamm-relocate` umgestellt.
- CNN-Embeddings hängen am Dateipfad. Deshalb analysiert der nächste Analyse-Job den Eintrag
  neu; das alte Embedding verfällt durch die Datenbankwartung.
- Bei Dateischutz wird das Paar trotzdem gebildet, denn dabei wird keine Datei bewegt.

**Metadaten eines Paars:**

- Maße, Datum und EXIF kommen aus der RAW-Datei. Fehlt dort ein Wert, wird er aus dem JPEG
  ergänzt.
- Sidecars werden von beiden Dateien gelesen. Bei Bewertung, Farben und Texten gewinnt
  `bild.CR3.xmp`, die Tags beider Dateien werden vereinigt.

**Ohne die Funktion `raw`** (z. B. Typ `generative`):

- Neue RAW-Dateien werden übergangen. Der Ordner-Import zählt sie als `skipped_raw`, damit
  die Meldung erklärt, warum Dateien fehlen.
- Vorhandene RAW-Einträge bleiben im Katalog und sichtbar, denn der Typ löscht nichts.

## 7. Darktable-Import

- Der Darktable-Import liest weiterhin nur und nimmt RAW-Dateien wie bisher auf, sofern der
  Katalog `raw` hat. Ohne `raw` übergeht er RAW-Bilder und zählt sie wie oben.
- **Gruppen:** Darktable-Gruppen (`group_id`) aus genau einer RAW-Datei und einem gleichnamigen
  JPEG werden zu einem Paar wie in Abschnitt 6. Die Daten nimmt der Import von der RAW-Datei.
  Hat das JPEG eigene Tags, kommen sie dazu; eine abweichende Bewertung des JPEGs verwirft er
  und nennt sie im Ergebnis (`pair_conflicts`).
- **Versionen:** Darktable-Versionen (Duplikate derselben RAW-Datei, `version > 0`) bleiben
  eigene Einträge wie bisher, weil sie verschiedene Bearbeitungen sind.
- **Wiederholter Import:** Ein wiederholter Import fügt weiter nur neue Bilder hinzu. Ein
  Bild, das schon als Begleitbild eines Paars im Katalog steht, gilt als vorhanden.

## 8. Anzeige

**Vorschaubild** (`ensure_thumbnail`):

- Bei einem Paar wird das Begleitbild verkleinert. Es ist schneller und zeigt die
  Bildwirkung der Kamera.
- Sonst wird `raw_picture(path)` verkleinert.
- Für die Gültigkeit zählt weiter die Änderungszeit von `path`. Ändert sich das Begleitbild,
  merkt das die Katalogprüfung (Abschnitt 10).

**Darstellungskopie** (`/images/{id}/file?display=true`):

- Bei einem Paar wird das Begleitbild ausgeliefert, so wie es ist. Browser zeigen JPEG
  direkt, eine Kopie ist nicht nötig.
- Sonst entsteht eine WebP-Kopie mit `DISPLAY_SIZE` aus `raw_picture(path,
  MIN_DISPLAY_PREVIEW)`, im Thumbnail-Cache wie bei PSD und TIFF.
- `display=false` liefert weiterhin die RAW-Datei selbst, z. B. zum Herunterladen.

**API:** `CatalogImageOut` bekommt diese Felder:

- `raw: bool`
- `companion: {path, filename, size} | null`

**Oberfläche:**

- Die Kachel zeigt ein Abzeichen **RAW**, bei einem Paar **RAW+JPG**.
- Die Lightbox zeigt die Darstellungskopie. Bei einem Paar gibt es einen Umschalter „JPEG“ /
  „RAW-Vorschau“, Vorgabe ist JPEG.
- Der Infobereich nennt beide Dateien mit ihrer Größe.
- `ExifOverlay` und die Aufnahmedaten funktionieren ohne Änderung.
- `FilterBar`: Die Auswahl „Alle Dateiarten“ bekommt die Option „nur RAW“ (`FilterIn.media
  = "raw"`: Bilder mit einer RAW-Endung). Sie erscheint nur in Katalogen mit `raw`.

## 9. Dateioperationen

Das Begleitbild gehört zum Eintrag wie seine Sidecars:

| Operation | Verhalten |
|---|---|
| Verschieben, Umbenennen (Ordneransicht, `relocate`) | RAW, Begleitbild und die Sidecars beider wandern zusammen. Ein Umbenennen benennt beide gleich. |
| Löschen (Papierkorb) | RAW, Begleitbild, `bild.CR3.xmp`, `bild.JPG.xmp` und die Prompt-JSON in den Papierkorb (`move_group_to_trash`) |
| Ordner löschen (`folder_deletion.py`) | wie Löschen, das Begleitbild zählt nicht als „Rest des Ordners“ |
| Entfernen aus dem Katalog | Dateien bleiben. Auch das Begleitbild gilt als entfernt und kommt nicht durch die Ordnerüberwachung zurück. |
| Ordner aufteilen, Hotfolder | Ein Paar zählt als ein Bild und wandert zusammen. In der Regel nicht relevant, weil `photo` kein Aufteilen hat. |
| Hochskalieren | Abgelehnt für RAW-Einträge (`is_upscalable`), auch bei Paaren. Erst später: das Begleitbild hochskalieren. |
| PSD→JPEG, Video umwandeln | nicht betroffen |
| XMP-Export | schreibt `bild.CR3.xmp` (in Darktables Sidecar gemischt) und lässt `bild.JPG.xmp` unverändert |
| JSON-Export | nennt `companion_path` |

Bei Dateischutz bleibt alles wie bisher: kein Löschen, kein XMP-Export.

**Begleitbild lösen** ist eine Aktion im Infobereich. Danach wird das JPEG ein eigener
Eintrag mit einer Kopie von Bewertung, Tags und Feldern, und die RAW-Datei bleibt allein.
Der umgekehrte Weg „zu Paar verbinden“ nimmt zwei ausgewählte Einträge (eine RAW-Datei und
ein JPEG im selben Ordner mit gleichem Namen) und vereinigt sie nach den Regeln aus
Abschnitt 6.

## 10. Prüfung und Audit

- **Katalogprüfung:** Sie bemerkt ein verschwundenes Begleitbild. `companion_path` wird dann
  geleert und das Log nennt es; die RAW-Datei bleibt der Eintrag. Ein geändertes Begleitbild
  (Änderungszeit) lässt das Vorschaubild neu entstehen.
- **`yamm-catalog-audit`:** Das Audit kennt RAW-Endungen und Begleitbilder. Ein JPEG, das als
  Begleitbild eingetragen ist, gilt nicht als „Datei ohne Eintrag“. Ein Paar auf der Platte,
  dessen Teile zwei Einträge sind, meldet das Audit als Hinweis (`unpaired`).
- **`yamm-image-check`:** Die Bildprüfung liest RAW-Dateien über `read_raw` und
  `raw_picture`.

## 11. Nicht Teil davon

- Entwickeln, Belichtungskorrektur, Weißabgleich und Zuschnitt. Dafür bleibt Darktable oder
  ein anderer RAW-Entwickler.
- Darktables Historie lesen oder anwenden, auch nicht für die Vorschau.
- In RAW-Dateien schreiben oder DNG erzeugen.
- HEIC/HEIF, die ebenfalls als Begleitbild denkbar wären. Das bleibt ein eigener Punkt.
- Video-RAW (BRAW, R3D, CinemaDNG-Sequenzen).
- Mehr als zwei Dateien je Eintrag, z. B. RAW+JPEG+TIFF.

## 12. Offene Punkte (vor der Umsetzung prüfen)

**Stand 2026-12-06 (Schritt 1):** Für Python 3.14 gibt es Wheels: `rawpy` 0.28 (cp314,
manylinux_2_28 x86_64/aarch64, LibRaw 0.22 eingebaut, kein Systempaket nötig) und
`exifread` 3.5 (reines Python). Mit `builtin_types=True` gibt `exifread` Daten als
`2026-05-04 12:30:15` aus; `read_raw` nimmt beide Schreibweisen an. Fehlen Werte (z. B.
bei CR3), ergänzt `read_raw` sie aus dem EXIF-Block des eingebetteten Vorschaubilds. Mit
echten CR3- und RAF-Dateien ist das noch zu prüfen, ebenso der Speicherbedarf.
**Echte Dateien (2026-12-06):** `tests/shared/test_raw_samples.py` prüft RAW-Dateien aus
`var/raw-samples/` (nicht im Repo, `YAMM_RAW_SAMPLES` nennt einen anderen Ordner; ohne
Dateien übersprungen). Erste Ergebnisse: Sony ILCE-5000 (ARW) und Nikon Z 6 (NEF) liefern
alle EXIF-Werte; beim NEF ist `LensModel` leer (manuelles Objektiv). Fehlt `LensModel`,
nennt YAMM das Objektiv nach `LensSpecification` (`105mm F1.4`, `lens_name` in
`shared/exif.py`, auch für JPEGs). Die
ARW bettet nur eine 1920×1080-Vorschau ein, einen 16:9-Ausschnitt des 3:2-Bildes.
`raw_picture` nimmt deshalb keine Vorschau, deren Seitenverhältnis um mehr als 3 % vom Bild
abweicht, und entwickelt stattdessen (0,3 s, rund 130 MB Spitze bei 20 MB). Das NEF bringt
eine Vorschau in voller Größe mit: 0,9 s und rund 210 MB Spitze für das Vorschaubild.
Seitdem dekodiert `raw_picture(path, min_size)` eine JPEG-Vorschau verkleinert (Pillows
`draft`, 1/2 bis 1/8, die längste Seite bleibt mindestens `min_size`) und kopiert sie nicht
mehr, wenn nichts zu drehen ist: 0,13 s und rund 23 MB. `read_raw` liest von der Vorschau
nur noch den Kopf mit den EXIF-Daten.
CR3 und RAF sind noch offen.
**Schritt 2 (2026-12-06):** `import_folder`, `run_import`/`import_darktable` und die
Überwachung bekommen `raw` (die Funktion des Katalogtyps). Der Ordner-Import prüft das
Extra selbst (`reads_raw`); der Darktable-Import braucht es nicht und richtet sich nur nach
dem Typ. Die Ordneransicht liest `MediaSettings.raw`.
**Schritt 3 (2026-12-06):** Die Migration `raw_companion` legt nur `companion_path` an.
`companion_size` entfällt: Die Größe wird wie `file_size` beim Abruf gelesen, eine
gespeicherte Größe könnte veralten. Die Paar-Logik für vorhandene Einträge liegt in
`thumbnail_viewer/pairing.py`. Außer dem nachträglichen Paar zu einem vorhandenen JPEG
bekommt auch ein vorhandener RAW-Eintrag ein später auftauchendes JPEG. Vorschaubild,
Darstellungskopie und die API-Felder aus Abschnitt 8 gehören schon zu diesem Schritt.
Das Vorschaubild eines Paars gilt, solange es die spätere Änderungszeit von RAW-Datei
und JPEG trägt; ein geändertes JPEG erzeugt es also ohne die Katalogprüfung neu.
**Schritt 4 (2026-12-06):** Verschieben in der Ordneransicht und mit `yamm-relocate --move`
erkennt das Paar auf der Platte (gleiche Regel wie der Import). Wer die RAW-Datei oder das
JPEG nennt, verschiebt beide. Ein Umbenennen einzelner Bilddateien gibt es in YAMM nicht
(Bilddateien behalten ihren Namen), deshalb entfällt „benennt beide gleich“. Beim Aufteilen
wandert die RAW-Datei wie ein Sidecar mit der Gruppe ihres JPEGs und zählt nicht mit. Das
Audit-Ergebnis `unpaired` ist ein Hinweis: `clean` bleibt wahr, der Exit-Status 0. Fehlt
ein Begleitbild, löscht die Katalogprüfung auch die Vorschaubilder des Eintrags; ein
zwischengespeichertes JPEG-Vorschaubild bliebe sonst gültig, wenn das JPEG älter als die
RAW-Datei war.
**Schritt 5 (2026-12-06):** Die Lightbox bekommt allgemeine Ansichten (`LightboxItem.views`,
Umschalter in der Kopfzeile); die RAW-Vorschau eines Paars liefert
`/file?display=true&raw=true`. „nur RAW“ filtert nach der Dateiendung (`media=raw`, auch in
gespeicherten Filtern). „Begleitbild lösen“ (Infobereich, `POST /images/detach-companion`)
kopiert Bewertung, Ablehnung, Farben, Texte, Datum, Kamera und Tags; Serie, Prompt und
Hochskalierungen bleiben beim RAW-Eintrag. „Zu Paar verbinden“ (Auswahlleiste bei genau
diesen zwei Einträgen, `POST /images/join-pair`) behält den RAW-Eintrag: Bewertung, Farben
und Texte des JPEG-Eintrags füllen nur Lücken, Ablehnung gilt, wenn einer abgelehnt ist,
Tags werden vereinigt, Serie und Prompt-Verknüpfung wandern mit, wenn der RAW-Eintrag
keine hat. Der JPEG-Eintrag entfällt, ohne als entfernt zu gelten. Hat das JPEG mehrere
Darktable-Versionen, wird nicht verbunden. Keine der beiden Aktionen bewegt Dateien; sie
gehen deshalb auch mit Dateischutz.
`raw_picture` gibt wie `poster_frame` ein fertiges Bild zurück (im `with`-Block zu
benutzen), keinen Kontextmanager. Die Tests erzeugen ihre DNG-Dateien selbst
(`tests/raw.py`).

- **Wheels:** Gibt es `rawpy`- und `exifread`-Wheels für Python 3.14 unter Linux, also im
  Container und in WSL? Wenn nicht: LibRaw über das Systempaket und `rawpy` aus den
  Quellen, und das Container-Image muss das abbilden.
- **CR3 und RAF:** Wie gut liest `exifread` diese Formate? CR3 ist kein TIFF-Format. Als
  Notlösung kommen die EXIF-Daten des eingebetteten Vorschaubilds über Pillow infrage.
- **Speicher:** `rawpy.imread` liest die ganze Datei. Bei 50–100 MB großen RAWs und
  `maintenance_workers` parallelen Prüfungen ist der Speicherbedarf zu messen, ggf. bekommen
  RAWs eine eigene, kleinere Zahl Arbeiter.
- **Wer führt im Paar:** Die Spezifikation lässt die RAW-Datei führen, weil sie das Original
  ist und Darktable es ebenso hält. Wer vor allem JPEGs nutzt und RAWs nur aufhebt, würde
  das JPEG führen lassen. Ein Katalogschalter wäre möglich, ist aber nicht vorgesehen.

## 13. Tests

- `is_raw`, `RAW_SUFFIXES`: Groß- und Kleinschreibung. `is_media` mit und ohne RAW.
- `pair_companions`: ein Paar, Groß- und Kleinschreibung, mehrdeutige Namen ergeben keine
  Paare, ein JPEG ohne RAW bleibt allein, ein Paar in verschiedenen Ordnern ist kein Paar.
- `read_raw` und `raw_picture` mit kleinen Beispieldateien (eine DNG, die der Test erzeugt
  oder als Fixture mitbringt, und eine Datei ohne Vorschaubild für den Entwicklungsweg).
  Ohne das Extra werden die Tests übersprungen.
- Ordner-Import in `photo`: Paar ergibt einen Eintrag mit `companion_path`, EXIF aus der
  RAW-Datei, Tags aus beiden Sidecars. In `generative`: keine RAW-Einträge, `skipped_raw`
  gezählt.
- JPEG schon im Katalog, dann kommt die RAW-Datei: ein Eintrag, Bewertung und Tags bleiben,
  `path` zeigt auf die RAW-Datei.
- Darktable-Import: Gruppe aus RAW und JPEG ergibt ein Paar, `pair_conflicts` bei
  abweichender Bewertung, Versionen bleiben getrennt.
- Vorschau und Darstellungskopie: Paar liefert das JPEG, RAW allein liefert WebP.
- Dateioperationen: Verschieben, Umbenennen und Löschen nehmen Begleitbild und beide Sidecars
  mit. Hochskalieren eines RAW-Eintrags ergibt 422 mit Begründung.
- Katalogprüfung: verschwundenes Begleitbild leert `companion_path`.
- Audit: Begleitbild ist kein „Datei ohne Eintrag“, `unpaired` wird gemeldet.
- XMP-Export in eine Darktable-Sidecar-Datei: die Historie (`darktable:history`) bleibt
  Byte für Byte erhalten, nur YAMMs Felder ändern sich.
- E2E: Kachel mit Abzeichen RAW+JPG, Lightbox mit Umschalter, Filter „nur RAW“ nur in
  Katalogen mit `raw`.

## 14. Umsetzung in Schritten

1. `RAW_SUFFIXES`, Extra `raw`, `shared/raw.py` (`read_raw`, `raw_picture`), `open_picture`
   für Vorschau, Darstellungskopie, Prüfung, Analyse und Captioner. Danach lassen sich die
   RAWs aus dem Darktable-Import anzeigen.
2. Ordner-Import und Ordnerüberwachung mit `raw` (Funktion des Katalogtyps), `skipped_raw`,
   Status `raw` in `/stats` und auf der Statusseite.
3. Migration `raw_companion`, Paare beim Import (auch nachträglich zu einem vorhandenen
   JPEG), Darktable-Gruppen.
4. Dateioperationen mit Begleitbild (Verschieben, Umbenennen, Löschen, Entfernen, Ordner
   löschen), Katalogprüfung, Audit.
5. Oberfläche: Abzeichen, Umschalter in der Lightbox, Infobereich, Filter „nur RAW“,
   „Begleitbild lösen“ und „zu Paar verbinden“.

Wie jede Migration geht auch `raw_companion` erst mit einem Release in die echten Kataloge.
