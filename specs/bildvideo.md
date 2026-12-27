# Video aus Bildern

Stand 2026-12-07 (YAMM 0.68.0). Alle Schritte aus Abschnitt 11 sind umgesetzt. Wunsch: aus einzelnen
Katalogbildern ein Video erstellen. Den Anfang macht die **Bildfolge**: Jedes Bild ist ein
Frame, etwa die nummerierten Einzelbilder einer generierten Animation oder ein Zeitraffer.
Die Diashow als Video (Bildschirmformat, Einpassen) kam danach dazu (Abschnitt 8).

## 1. Ausgangslage

- `shared/video.py` kodiert mit PyAV (Extra `video`) bereits H.264 für Browser
  (`_transcode`: `libx264`, `yuv420p`, gerade Kanten, `_CRF = "23"`,
  `_PRESET = "veryfast"`).
- Der GIF-Join (`gifjoin_api.py`, `shared/gifjoin.py`) ist das Muster für „Hintergrundjob
  erzeugt aus Katalogbildern eine neue Datei und nimmt sie in den Katalog auf“:
  - `_target` sucht einen freien Namen neben dem ersten Bild, mit Dateischutz in
    `<Upscaler> OutputDir`;
  - die Arbeit läuft auf einer eigenen Queue (`JobRunner`, `CancelToken`, Fortschritt);
  - `import_folder(..., files=[target])` nimmt das Ergebnis auf;
  - `_inherit` übernimmt die Felder (`INHERITED`) und die Tags des ersten Bildes;
  - danach stößt `queue_analysis` die Analyse an.
- `needs_rendering` und `get_thumbnail(..., (DISPLAY_SIZE, DISPLAY_SIZE))` liefern die
  Darstellungskopie für PSD, TIFF und RAW (`shared/media_api.py`, `specs/raw.md`).
- Die Kollation `yamm_natural` sortiert Dateinamen natürlich (`frame_2` vor `frame_10`,
  `_NATURAL_NAME` in `catalog.py`).
- Videos im Katalog bekommen beim Import ein Vorschaubild und `video_playback`. Eine MP4
  mit H.264 ist `native` und läuft in der Lightbox ohne Umwandlung.
- Die Diashow-Spec (`specs/diashow.md`, Abschnitte 7 und 8) verweist für den Video-Export
  auf diese Spec.

## 2. Ziel

- **Bildfolge:** Ausgewählte Katalogbilder werden in fester Reihenfolge zu einer MP4
  (H.264, `yuv420p`, ohne Ton), wobei jedes Bild einen Frame ergibt.
- **Takt:** 1–60 fps, Standard 4. Alternativ **Sekunden pro Bild** (0,1–60 s in
  Zehnteln) für Fotoserien: Das Video läuft dann mit `HOLD_FPS = 2` (Zeiten, die keine
  halben Sekunden sind, mit `TENTHS_FPS = 10`, Überblenden mit 30 fps), und jedes Bild bekommt so viele gleiche Frames, wie seine Zeit verlangt (`hold`; 2,5 s = 5 Frames).
  Gleiche Frames kosten in H.264 kaum Platz. Die Folge läuft einmal, n-mal (bis 20) oder
  als **Ping-Pong** (vorwärts, dann rückwärts, ohne die Endbilder doppelt zu zeigen).
- **Reihenfolge:** wie im Raster, nach Dateiname (natürlich), nach Aufnahmedatum oder von
  Hand. Jede Reihenfolge lässt sich umdrehen.
- **Ergebnis:** Die MP4 wird ein neuer Katalogeintrag und übernimmt auf Wunsch (Standard
  an) Tags und Felder des ersten Bildes. Die Bilder bleiben unverändert.
- **Speicher:** Das Video wird gestreamt. Es liegen nie mehr als ein Bild und ein Frame im
  Speicher, sodass auch 10 000 Bilder gehen.
- **Abbrechen** ist jederzeit möglich, ohne dass eine halbe Datei zurückbleibt.

## 3. Platz im Code

Wie der GIF-Join gibt es kein eigenes App-Modul, sondern einen reinen Kern in `shared` und
einen Router im `thumbnail_viewer`:

```
src/yamm/shared/image_video.py                     Kodierung (PyAV + Pillow), ohne DB, testbar
src/yamm/apps/thumbnail_viewer/imagevideo_api.py   Router, Job, Zielname, Aufnahme
src/yamm/apps/thumbnail_viewer/new_media.py        gemeinsam mit dem GIF-Join: freier
                                                   Zielname, Felder und Tags übernehmen
src/yamm/apps/thumbnail_viewer/frontend/src/components/ImageVideoDialog.tsx
src/yamm/apps/thumbnail_viewer/frontend/src/imagevideo/settings.ts       Einstellungen, Frames zählen
src/yamm/apps/thumbnail_viewer/frontend/src/imagevideo/useImageVideo.ts  Extra vorhanden?
```

- `_target` und `_inherit` wandern aus `gifjoin_api.py` nach `new_media.py`
  (`free_target(folder, stem, suffix)` und `inherit(factory, source_id, path)`) und werden
  von beiden Routern benutzt. `INHERITED` geht mit.
- `_CRF` und `_PRESET` aus `shared/video.py` werden öffentlich (`CRF`, `PRESET`), damit
  beide Kodierer gleich klingen.
- `deps.py` bekommt `imagevideo_jobs = JobRunner()` und trägt die Queue als „Bildvideos“ in die
  Liste der Queues ein (neben `("GIFs", self.gifjoin_jobs)`). So zeigt die
  Jobs-Übersicht sie automatisch. Der Name ist nicht „Video“, weil die Queue „Videos“
  schon die abspielbaren Kopien umwandelt. Die Art des Jobs heißt `imagevideo`
  („Video aus Bildern“ in `JobsButton.tsx`).

## 4. Ablauf

### 4.1 Start

- **Auswahlleiste:** „Dateien ▾“ → „🎞 Video erstellen…“ öffnet den Dialog. Stapel zählen
  als alle ihre Bilder (`wholeIds`). Über 10 000 Bilder ist der Knopf gesperrt.
- **Tab „Serien“:** Ein 🎞 auf der Karte einer Serie, neben dem ▶ der Diashow, öffnet den
  Dialog für alle Bilder der Serie (ein Menü je Serie gibt es nicht). Die Ids kommen über
  `POST /api/catalog/images/ids` mit dem Filter der Serie, also in Serienreihenfolge.
- Ohne Extra `video` fehlen beide Knöpfe. Abgefragt wird das einmal je Seite über
  `GET /api/image-video`, das `{"available": bool}` liefert (`useImageVideoAvailable`).
- Solange der Dialog offen ist, sind die Rastertasten aus (`useGridKeys`), sonst leerte
  Esc die Auswahl und nähme der Lightbox des Dialogs das Esc weg.

### 4.2 Dialog

- Kopf: „n Bilder → m Frames, Dauer s“, aus `POST /api/image-video/preview`. Übersprungene Bilder werden genannt („3
  übersprungen: 2 Videos, 1 PDF“).
- Felder: fps, Wiederholung (1× … 20×, Ping-Pong), Reihenfolge, Umdrehen, Größe, Name, und
  „Tags und Felder des ersten Bildes übernehmen“.
- **Von Hand sortieren** geht bis 200 Bilder (`MAX_MANUAL`): „von Hand“ in der
  Reihenfolge zeigt eine Liste mit kleinen Vorschaubildern, Namen und ▲▼ wie im
  `GifJoinDialog`; ein Eintrag lässt sich auch an eine andere Stelle ziehen. Die Liste
  beginnt mit der Reihenfolge, die gerade gewählt war, ohne die übersprungenen Bilder
  (`ids` der Vorab-Abfrage). Darüber ist die Option gesperrt und nennt die Grenze.
  „Umgedreht“ entfällt dabei. Die Sortierung von Hand gehört zu einem Video und wird
  nicht gemerkt (`imagevideo/order.ts`).
- Das erste Bild der gewählten Reihenfolge erscheint als Vorschau mit seinem Namen. So
  fällt eine falsche Sortierung vor dem Rendern auf.
- „Video erstellen“ startet den Job. Wie beim GIF-Join zeigt der Dialog den Fortschritt.
  „Im Hintergrund“ schließt ihn, der Job läuft weiter und steht in der Jobs-Übersicht
  (⟳). „Abbrechen“ bricht den Job ab.
- Ist das Video fertig, öffnet „▶ Ansehen“ es in einer Lightbox über dem Dialog. Das geht
  auch im Tab „Serien“, wo es keine Meldungsleiste gibt. „Schließen“ meldet in der
  Katalogansicht „<Name> wurde angelegt.“ und lädt sie neu.

### 4.3 Auswahl der Bilder (Server)

1. Der Server lädt die Bilder zu den Ids neu und vertraut der Liste des Browsers nicht.
   Abgelehnte Bilder, Videos, PDFs und fehlende Dateien (`missing`) fallen heraus. Bleibt
   nichts übrig, antwortet er mit 422 („Keine Bilder für ein Video“).
2. Die Reihenfolge:
   - `grid`: wie die übergebenen Ids;
   - `name`: `ORDER BY` Ordner, dann Dateiname mit `yamm_natural`;
   - `date`: Aufnahmedatum, bei Gleichstand Dateiname;
   - `manual`: wie `grid` (der Dialog schickt die Ids schon sortiert).

   `reverse` dreht die Liste danach um.
3. Die Wiederholung baut die Frame-Folge als Liste von Indizes. Ping-Pong mit `a b c d`
   ergibt `a b c d c b`, einmal gespielt. Mit Wiederholung n wird diese Folge n-mal
   aneinandergehängt; ein Video mit Ping-Pong und n = 2 endet also auf `b`, wodurch
   die Schleife beim Abspielen nahtlos ist.
4. Grenzen: höchstens `MAX_IMAGES = 10_000` Bilder und `MAX_FRAMES = 180_000` Frames
   (rund 100 min bei 30 fps beim Überblenden). Darüber antwortet der Server mit 422 und dem Text der Grenze.

### 4.4 Größe

- **Standard „wie das erste Bild“:** Die Größe des ersten Bildes nach der EXIF-Drehung ist
  die Größe des Videos. Die lange Kante wird auf höchstens 3840 verkleinert, und beide
  Kanten werden auf gerade Zahlen abgerundet.
- **Alternativ 720p, 1080p, 2160p:** Die kurze Kante bekommt 720, 1080 oder 2160 Pixel,
  die lange folgt dem Seitenverhältnis des ersten Bildes (gerade gerundet).
- Bilder mit anderem Format werden **ganz eingepasst** (LANCZOS) und auf Schwarz mittig
  gesetzt. Beschneiden oder unscharfen Hintergrund gibt es erst mit der Diashow
  (Abschnitt 8).
- Kleinere Bilder werden auf die Videogröße hochgerechnet, weil alle Frames gleich groß
  sein müssen. Bilder, die genau passen, bleiben unskaliert.

### 4.5 Kodierung (`shared/image_video.py`)

```python
@dataclass(frozen=True, slots=True)
class SequenceSpec:
    frames: Sequence[Path]  # schon in Frame-Reihenfolge, Wiederholung eingerechnet
    fps: int
    size: tuple[int, int]  # gerade Kanten
    loader: Loader = load_image  # liefert RGB, gedreht, unskaliert


def frame_order(count: int, repeat: int = 1, *, pingpong: bool = False) -> list[int]: ...
def video_size(first: tuple[int, int], choice: VideoSize = VideoSize.FIRST) -> tuple[int, int]: ...
def encode_sequence(
    spec: SequenceSpec, target: Path, on_progress: FrameProgressFn, check: CheckFn
) -> SequenceResult: ...
```

- Die Ausgabe geht nach `target.with_suffix(".mp4.part")` mit `av.open(..., "w",
  format="mp4", options={"movflags": "+faststart"})`. Am Ende wird sie umbenannt. Bei
  Fehler oder Abbruch wird die `.part`-Datei in `finally` gelöscht.
- Der Video-Stream ist `libx264` mit `rate=Fraction(fps)`, `pix_fmt="yuv420p"` und den
  Optionen `crf=CRF` und `preset=PRESET`. Frames bekommen `pts = i` und
  `time_base = 1/fps`.
- Für jeden Frame-Index: Bild laden (oder dasselbe Bild wie beim vorigen Frame
  wiederverwenden, das ein Element merkt), einpassen,
  `av.VideoFrame.from_image(...).reformat(format="yuv420p")` und kodieren. Vor jedem Frame
  läuft `check()`, damit Abbrechen wirkt. Zum Schluss `encode(None)` zum Leeren.
- **Laden:** `load_image` (im Kern, ohne Medienwege) öffnet das Bild mit Pillow, wendet
  `ImageOps.exif_transpose` an und setzt Alpha auf Schwarz (`prepare`). Bei animierten
  GIFs nimmt es nur das erste Bild. Der **Loader** des Routers wählt nur die Datei: bei
  `needs_rendering` die Darstellungskopie aus dem Cache
  (`get_thumbnail(..., (DISPLAY_SIZE, DISPLAY_SIZE))`, also auch PSD, TIFF und RAW),
  sonst das Original, und reicht sie an `load_image` weiter.
- Ein Bild, das sich nicht laden lässt, bricht den Job **nicht** ab. Es wird durch das
  vorige Bild ersetzt (beim ersten durch Schwarz) und im Ergebnis gezählt
  (`unreadable: [Dateiname, …]`).
- `on_progress(done, name)` meldet jeden Frame. Der Job macht daraus den Fortschritt
  `{"phase": "encode", "done": i, "total": len(frames), "current": name}`.
  Diese Schlüssel versteht `summarise` in `jobs_api.py` schon. `image_ids` darf **nicht**
  im Fortschritt stehen, weil `summarise` den Job sonst für Bildtexte hielte.

### 4.6 Ergebnis

- Der Name ist `<Stamm des ersten Bildes>_video.mp4`, bei Bedarf `_video2.mp4` usw.
  (`free_target`, `MAX_NAMES`). Ein eigener Name aus dem Dialog ersetzt den Stamm.
  Erlaubt sind keine Pfadtrenner, und die Endung ist immer `.mp4`.
- Der Ordner ist der des ersten Bildes der Reihenfolge, mit Dateischutz
  `<Upscaler> OutputDir`, genau wie beim GIF-Join.
- Danach folgen `import_folder(factory, target.parent, files=[target])`, auf Wunsch
  `inherit(...)` vom ersten Bild und `queue_analysis(state)`.
- Das Ergebnis des Jobs ist `{"image_id", "filename", "frames", "seconds",
  "unreadable"}`.

### 4.7 API

| Methode | Pfad | Wirkung |
|---|---|---|
| `GET` | `/api/image-video` | `{"available": bool}` (Extra `video` installiert) |
| `POST` | `/api/image-video/preview` | Bilder, Frames, Dauer, Übersprungene, erstes Bild |
| `POST` | `/api/image-video` | Job starten, 202 mit Job |
| `GET` | `/api/image-video/{job}` | Zustand des Jobs |
| `POST` | `/api/image-video/{job}/cancel` | abbrechen |

Eingabe (`ImageVideoIn`, Pydantic, Grenzen im Modell):

```json
{
  "image_ids": [1, 2, 3],
  "mode": "sequence",
  "fps": 4,
  "seconds_per_image": null,
  "repeat": 1,
  "pingpong": false,
  "order": "grid | name | date | manual",
  "reverse": false,
  "size": "first | 720 | 1080 | 2160",
  "name": null,
  "inherit": true
}
```

`mode` ist `sequence` oder `slideshow` (Abschnitt 8), dazu gehört `fit`
(`contain | cover | blur`).

Die Ausgabe (`ImageVideoJobOut`) hat die Felder `id`, `status`, `progress`, `error`,
`image_id` und `filename`, wie `GifMergeJobOut`.

Die Vorab-Abfrage nimmt dieselbe Eingabe und liefert `ImageVideoPreviewOut`:

```json
{
  "images": 2, "frames": 6, "seconds": 1.5,
  "skipped": {"rejected": 1, "videos": 1, "pdfs": 0, "missing": 0, "unknown": 1},
  "first": {"id": 12, "filename": "frame_1.png"}
}
```

`unknown` zählt Ids, deren Bilder inzwischen aus dem Katalog entfernt wurden. `ids`
nennt die verwendbaren Bilder in der Reihenfolge des Videos, aber nur bis `MAX_MANUAL`
Bilder (sonst leer): damit beginnt die Sortierung von Hand. Mehr als
`MAX_FRAMES` Frames ergeben auch hier 422, damit der Dialog die Grenze vor dem Start
zeigt.

## 5. Einstellungen

Für den ersten Schritt gibt es **keinen** Abschnitt in der Konfiguration. Die Funktion ist
da, sobald das Extra `video` installiert ist. Die letzten Werte des Dialogs (fps,
Wiederholung, Größe, Übernehmen) merkt sich der Browser je Katalog
(`localStorage`, `yamm.imagevideo.<katalog>`, mit `try/catch`), wie bei der Diashow.

| Einstellung | Werte | Standard |
|---|---|---|
| Tempo | Bilder pro Sekunde (1–60) oder Sekunden pro Bild (0,1–60) | 4 Bilder pro Sekunde (2 s pro Bild) |
| Wiederholung | 1–20, Ping-Pong an/aus | 1, aus |
| Reihenfolge | Raster, Dateiname, Datum, von Hand; umdrehen | Dateiname |
| Größe | wie erstes Bild, 720p, 1080p, 2160p | wie erstes Bild |
| Felder und Tags übernehmen | an/aus | an |

Die Reihenfolge steht standardmäßig auf Dateiname, weil Bildfolgen fast immer nummerierte
Dateien sind.

## 6. Katalogtyp und Dateischutz

- Die Funktion gibt es in **allen** Katalogtypen (`specs/katalogtyp.md`, Abschnitt 3), ein
  neues `Feature` braucht es nicht.
- Mit Dateischutz entsteht die Datei in `<Upscaler> OutputDir` statt neben den Bildern. Die
  Quellbilder werden nie verändert.
- Das neue Video zählt wie alle Videos nicht für das Aufteilen von Ordnern und den
  Hotfolder.

## 7. Nicht Teil davon

- Ton und Musik.
- Videoclips als Teil der Folge.
- Texteinblendungen und Wasserzeichen.
- Andere Formate als MP4/H.264 (WebM, GIF; animierte GIFs bleiben Sache des GIF-Joins).
- Eine Vorschau im Browser vor dem Rendern. Die Vorschau ist das erste Bild im Dialog und
  danach das fertige Video.
- Frames aus der Ordneransicht (Dateien außerhalb des Katalogs). Wie bei Bearbeiten und
  Diashow gilt die Funktion nur für Katalogbilder.

## 8. Diashow als Video (umgesetzt 2026-12-14)

`mode: "slideshow"` nutzt denselben Endpunkt, Dialog und Job:

- **Takt:** 1–60 ganze Sekunden pro Bild (`seconds_per_image`, Pflicht), Bildrate `fps` 30
  (Standard) oder 25, auch beim Schnitt. Ganze Sekunden, weil eine halbe bei 25 fps keine
  ganze Zahl Frames ist.
- **Übergang:** Schnitt oder Überblenden (0,2–2 s), sonst wie bei Sekunden pro Bild in der
  Bildfolge (Entscheidung 5).
- **Größe:** 720p, 1080p (Standard im Dialog) und 2160p sind ein 16:9-Bildschirm
  (`screen_size`). Sonst gäbe ein Hochformat als erstes Bild der ganzen Show sein Format.
  „wie das erste Bild“ bleibt wählbar.
- **Einpassen** (`fit`): `contain` (ganzes Bild auf Schwarz), `cover` (bildfüllend,
  mittig beschnitten) oder `blur` (ganzes Bild auf einer unscharfen, abgedunkelten Kopie
  seiner selbst; die Unschärfe wird bei 320 Pixeln Breite gerechnet).
- **Keine Wiederholung** und kein Ping-Pong im Dialog.
- **Start:** „🎞 Video…“ in der Bedienleiste der Diashow beendet die Show und öffnet den
  Dialog mit ihren Bildern in der gespielten Reihenfolge (auch gemischt) und ihren
  Einstellungen (`likeShow`). Das 🎞 einer Sammlung nimmt deren eigene
  Show-Einstellungen, wenn sie welche hat (`specs/diashow.md` 8), in der Reihenfolge der
  Sammlung. Das 🎞 neben „▶ Diashow“ nimmt den ganzen Filter. Im Dialog aus Auswahl und
  Serie schaltet „Art“ zwischen Bildfolge und Diashow um.
- **Einstellungen** je Art getrennt: `yamm.imagevideo.slideshow.<katalog>`, damit die
  Bildfolge weiter nach Dateiname und mit 4 fps beginnt.
- Den Dialog der drei Starts zeigt der `SlideshowProvider`. Solange er offen ist, ist die
  Lightbox dahinter ausgeblendet (sie nähme ihm sonst Esc weg) und kommt danach zurück.
- **Laufzeit** (12-Megapixel-JPEGs, 1080p, 30 fps, gemessen): 60 s Video in 12–17 s.

## 9. Entscheidungen (2026-12-07)

1. **Bildfolge zuerst**, die Diashow als Video folgt später (Abschnitt 8).
2. **Felder und Tags des ersten Bildes werden übernommen**, als Option, die standardmäßig
   an ist.
3. **Schlank wie der GIF-Join:** Kern in `shared/image_video.py`, Router im
   `thumbnail_viewer`. Es gibt kein Modul `apps/slideshow/`; `specs/diashow.md`
   Abschnitt 8 verweist hierher.
4. **Sekunden pro Bild und Standard 4 fps (2026-12-08):** Mit 12 fps liefen Fotoserien zu
   schnell durch. „Sekunden pro Bild“ hält jedes Bild auf mehreren Frames (Abschnitt 2),
   ohne auf den Diashow-Modus (Abschnitt 8) zu warten. Ein im Browser schon gespeicherter
   Wert bleibt, bis er im Dialog geändert wird.
5. **Fließende Reihenfolge und Überblenden (2026-12-08):** Für Fotoserien ordnet
   `order: "flow"` ähnliche Bilder nacheinander: die Vektoren der Duplikat-Analyse (CNN,
   über den Dateipfad) oder, wo mehr Bilder welche haben, der Inhaltssuche (SigLIP), nie
   gemischt; das erste Bild nach Namen bleibt vorn, ein Nächster-Nachbar-Weg wird mit
   2-opt höchstens 3 s lang verkürzt (`flow_order`), Bilder ohne Vektor kommen ans Ende
   (`unordered`), höchstens 3000 Bilder. Mit Sekunden pro Bild blendet
   `transition: "fade"` (Standard im Dialog) über: 30 fps (zuerst 24 fps, siehe Entscheidung 6), 0,2–2 s, höchstens die halbe
   Zeit eines Bildes; die Überblend-Frames liegen am Ende der Zeit eines Bildes, die Länge
   bleibt gleich. Ein Schnitt bleibt bei 2 fps. Die lokale LLM ordnet nicht: Vektoren
   sind schneller und vergleichen das Aussehen direkt.
6. **Überblenden mit 30 fps und weichem Verlauf (2026-12-08):** Mit 24 fps ruckelten
   Überblendungen: ein 60‑Hz-Bildschirm zeigt die Frames abwechselnd 2 und 3 Bildwechsel
   lang. Die Kodierung selbst war gleichmäßig (gemessen: gleich große Änderung von Frame zu
   Frame). Mit 30 fps steht jeder Frame genau 2 Bildwechsel lang, jede halbe Sekunde
   bleibt eine ganze Zahl Frames. Der Verlauf folgt `ease` (smoothstep) statt linear, so
   setzt die Überblendung nicht schlagartig ein und hört nicht schlagartig auf. Videos
   mit Überblenden haben keine B-Frames (`bframes=0`): x264 interpolierte die Überblendung
   sonst in Treppen (Paare gleicher Schritte, dann ein Sprung); das kostet nur in den
   Überblendungen etwas Platz, Standbilder bleiben fast umsonst.
7. **Kürzere Zeiten in der Bildfolge (2026-12-27):** Sekunden pro Bild gehen ab 0,1 s in
   Zehnteln, Überblenden ab 0,1 s. Es bleibt bei höchstens der halben Bildzeit, also gibt es
   eine Blende ab 0,2 s pro Bild (3 Zwischenbilder); darunter schneidet der Dialog und sagt
   es. Schnitte laufen bei ganzen und halben Sekunden weiter mit 2 fps, sonst mit 10 fps
   (`cut_fps`). Die Diashow behält ganze Sekunden und 0,2 s als kürzeste Blende.

## 10. Tests

- **`tests/shared/test_image_video.py`** (synthetische Bilder, `skipif` ohne PyAV):
  - Die Frame-Zahl des Videos ist gleich der Länge der Frame-Folge, die Dauer ist
    Frames/fps.
  - Ping-Pong `a b c d` ergibt `a b c d c b`; Wiederholung multipliziert die Folge.
  - Ein Hochformatbild in einem Querformatvideo bekommt schwarze Ränder (Pixel am Rand
    schwarz, in der Mitte nicht).
  - Ungerade Größen werden gerade, die lange Kante wird auf 3840 begrenzt.
  - Ein Abbruch nach einigen Frames hinterlässt weder `.mp4` noch `.mp4.part`.
  - Ein unlesbares Bild wird durch das vorige ersetzt und gemeldet.
  - Das Ergebnis hat laut `playback_plan` den Plan `native`.
- **API (`tests/test_imagevideo_api.py`):**
  - Abgelehnte Bilder, Videos und PDFs werden aussortiert. Ist nichts übrig, kommt 422.
  - `order=name` sortiert `frame_2` vor `frame_10`.
  - Mit Dateischutz liegt das Video in OutputDir, sonst neben dem ersten Bild. Ein
    belegter Name führt zu `_video2.mp4`.
  - Das Video ist danach ein Katalogeintrag mit den Tags und Feldern des ersten Bildes,
    mit `inherit: false` ohne.
  - Grenzen von fps, Wiederholung und `MAX_FRAMES` führen zu 422.
  - Der Job erscheint in `/api/jobs` unter der Queue „Bildvideos“ mit `done`/`total`.
- **GIF-Join:** Die bestehenden Tests laufen nach dem Umzug von `_target`/`_inherit`
  unverändert.
- **Rein (`imagevideo/settings.test.ts`):** Einstellungen je Katalog, kaputter Speicher,
  Grenzen, Frames zählen wie der Server (Ping-Pong, Wiederholung), Dauer in Worten.
- **E2E (`tests/e2e/viewer/test_media.py`, Diashow als Video in `test_slideshow.py`):**
  - zwei Bilder auswählen, Dialog öffnen, fps und Wiederholung ändern (Kopfzeile folgt),
    Video erstellen, „▶ Ansehen“ öffnet es, Esc schließt die Lightbox, „Schließen“
    meldet es und der Katalog hat ein Bild mehr; der nächste Dialog kennt die
    Einstellungen noch;
  - das 🎞 einer Serie öffnet den Dialog mit allen Bildern der Serie;
  - von Hand sortieren: die Liste beginnt nach Dateiname, ▲▼ und Ziehen ändern sie, das
    erste Bild und der Name des Videos folgen; der nächste Dialog steht wieder auf
    Dateiname.

## 11. Umsetzung in Schritten

1. ✓ `_target`/`_inherit` nach `new_media.py` umziehen, `CRF`/`PRESET` öffentlich machen.
   Die Tests des GIF-Joins sind grün.
2. ✓ `shared/image_video.py` mit `SequenceSpec`, Frame-Folge (Wiederholung, Ping-Pong),
   Einpassen und `encode_sequence`, mit Tests.
3. ✓ `imagevideo_api.py`: Router, Vorab-Abfrage, Auswahl und Reihenfolge, Loader, Job
   auf der Queue „Bildvideos“, Aufnahme und Übernehmen, mit API-Tests
   (`tests/integration/test_imagevideo.py`).
4. ✓ `ImageVideoDialog.tsx`: Start aus der Auswahlleiste und dem Tab „Serien“, Kopfzeile mit
   Frames und Dauer, Vorschau des ersten Bildes, Fortschritt und „▶ Ansehen“ im Dialog,
   Einstellungen im Browser (`imagevideo/settings.ts`, mit `node --test`).
5. ✓ Von Hand sortieren (bis 200 Bilder) im Dialog, mit ▲▼ und Ziehen. Dabei auch die
   Rastertasten während des GIF-Join-Dialogs abgeschaltet (Esc schloss ihn sonst nicht).
6. ✓ Dokumentation: README (Abschnitt „Video aus Bildern“), CHANGELOG („Unreleased“).
7. ✓ Diashow als Video (Abschnitt 8).
