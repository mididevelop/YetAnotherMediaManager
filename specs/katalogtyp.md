# Katalogtyp: KI-Bilder, Fotografie, Gemischt

Stand 2026-11-27 (YAMM 0.59.0). Wunsch: KI-generierte Bilder und Medien ohne Prompt getrennt
verwalten. Ein Katalog mit KI-Bildern braucht die Prompt-Funktionen, aber keine EXIF-Filter.
Ein Foto-Katalog braucht keine Prompts und kein Aufteilen der Ordner, dafür mehr EXIF und
später RAW-Dateien.

Ergänzung 2026-12-14: Dazu kam der Typ `digital_art` („Digital Art“): Funktionen wie
`generative` und zusätzlich `name_tags`, Tags aus Datei- und Ordnernamen (`specs/namen.md`).
`mixed` hat `name_tags` ebenfalls.
Ergänzung 2026-12-15: `video_upscale` (Videos mit Video2X hochskalieren) hat nur
`digital_art`, auch `mixed` nicht (`specs/videoskalierung.md`).
Ergänzung 2026-12-15 (2): `digital_art` hat keine Prompts mehr (`prompts`) und kein
Bildmodell (`captioner`): Digital Art ist nicht generiert, die Prompt-Filter und der
Prompt-Tab hatten dort nichts zu zeigen (beide Digital-Art-Kataloge: 0 Prompts).
Ergänzung 2026-12-26: `gps` (Karte, Ortsnamen, Ort von Hand setzen; `specs/gps.md`) haben
`photo` und `mixed`. Gelesen und gespeichert wird der Ort in jedem Katalog.
Ergänzung 2026-12-29: `video_upscale` hat auch `generative`.
Ergänzung 2027-01-01: `orientation` (Zeichen für Hoch-, Querformat oder Quadrat auf den
Kacheln; `specs/filterleiste.md`) haben `generative` und `mixed`.

## 1. Ausgangslage

- Jeder Katalog bietet alle Funktionen an. Die einzigen Schalter je Katalog sind
  `protect_files`, `folder_split` und `hotfolder` (Bool-Spalten in `catalog_info`). Jede
  Stelle fragt sie selbst ab, z. B. `check_split_allowed` in `files_api.py`
  (HTTP 403) oder `watch_api.py` (`state.catalog.hotfolder and not …protect_files`). Im
  Frontend geschieht das über `useFolderSplit()` und `useProtectedFiles()` in `catalog.ts`.
- Prompt-Sidecars werden bei jedem Ordner-Import gelesen (`folder_import.py` →
  `import_prompts`). Der Tab „Prompts“, die Prompt-Filter, die Prompt-Anzeige in der
  Lightbox und das Umwandeln (`/api/captions/prompts`) stehen in jedem Katalog zur
  Verfügung.
- Die EXIF-Werte `camera_model`, `lens`, `exposure_time`, `aperture`, `iso` und
  `focal_length` liegen schon als Spalten in `catalog_images`. Filtern kann man bisher nur
  nach Kamera und Objektiv (`FilterIn.camera`/`lens`), und die beiden Auswahlfelder
  erscheinen nur, wenn der Katalog Kameras kennt.
- RAW-Dateien werden nicht unterstützt.

## 2. Ziel

Jeder Katalog hat einen **Katalogtyp**. Daraus leitet YAMM ab, welche Funktionen der
Katalog anbietet:

| Typ (`kind`) | In der Oberfläche | Gedacht für |
|---|---|---|
| `generative` | KI-Bilder | Generierte Bilder mit Prompt-Sidecars |
| `photo` | Fotografie | Kamerabilder mit EXIF, später RAW |
| `mixed` | Gemischt | Alles, d. h. das heutige Verhalten |

**Der Typ blendet aus und sperrt, er löscht nichts.** Wechselt man den Typ, bleiben
Prompts, Vorschläge und Optionen in der Datenbank. Sie sind wieder da, wenn man
zurückwechselt.

**Gesperrt wird, was Daten erzeugt, Dateien bewegt oder Jobs startet. Lesen bleibt
erlaubt.** Lesende Endpunkte (`GET /api/prompts…`, Filter auf vorhandene Felder, Export)
bleiben unverändert. Die Oberfläche bietet sie nur nicht mehr an. So bricht kein
gespeicherter Filter und kein offener Link, und das Backend braucht weniger Sonderfälle.

## 3. Funktionen

Die Abfragen im Code gehen nicht an den Typ, sondern an eine **Funktion** (`Feature`).
Welche Funktionen ein Typ hat, steht an einer einzigen Stelle (Abschnitt 4).

| Funktion (`Feature`) | Umfang | `generative` | `photo` | `mixed` |
|---|---|:-:|:-:|:-:|
| `prompts` | Sidecars lesen, Tab „Prompts“, Prompt-Filter, Prompt in Lightbox und Infobereich, Umwandeln, Prompt als Hinweis für den Captioner, „Prompts einlesen“ (`digital_art`: –) | ✓ | – | ✓ |
| `folder_split` | Ordner aufteilen (`NN_name`) und Hotfolder | ✓ | – | ✓ |
| `gifjoin` | GIFs zusammenführen (zusätzlich zu `<GifJoin> Enabled`) | ✓ | – | ✓ |
| `exif_filters` | Filter nach Kamera, Objektiv, Brennweite, Blende, ISO und Belichtungszeit | – | ✓ | ✓ |
| `raw` | RAW-Dateien importieren und anzeigen (eigene Spezifikation, Abschnitt 9) | – | ✓ | ✓ |
| `video_upscale` | Videos mit Video2X auf 1280 hochskalieren (`specs/videoskalierung.md`; `digital_art`: ✓, Ergänzung 2026-12-15; `generative` seit 2026-12-29) | ✓ | – | – |
| `captioner` | Das Bildmodell (Captioner): Beschreiben, KI-Tag-Vorschläge, Themennamen, Prompt umwandeln. Für Digital Art und Fotografie zu schwach (ohne Prompt keine brauchbare Beschreibung), dort ganz ausgeblendet (Ergänzung 2026-12-15; `digital_art`: –) | ✓ | – | ✓ |
| `gps` | Karte, Ortsnamen, Ort von Hand setzen und löschen (`specs/gps.md`, Ergänzung 2026-12-26; `digital_art`: –) | – | ✓ | ✓ |
| `orientation` | Zeichen für Hochformat, Querformat oder Quadrat auf den Kacheln (`specs/filterleiste.md`, Ergänzung 2027-01-01; `digital_art`: –) | ✓ | – | ✓ |

**Für alle Typen gleich** bleiben Tags, Bewertung, Farben, Metadaten, Serien, Themen,
Duplikate, semantische Suche, Geschmacksprofil, Upscaler, Titel und Beschreibung per
Captioner (ohne Prompt-Hinweis bei `photo`), Videos, PDF, PSD, Dateischutz, Wartung,
Ordneransicht und Darktable-Import. Der Darktable-Import bleibt in allen Typen erhalten,
weil eine Darktable-Bibliothek auch generierte Bilder enthalten kann.

`folder_split` deckt bewusst Aufteilen *und* Hotfolder ab, denn der Hotfolder füllt
nummerierte Ordner und ergibt ohne Aufteilen keinen Sinn. Die beiden Katalogoptionen
bleiben eigene Schalter. Wirksam ist eine Option nur, wenn sie eingeschaltet ist **und** der
Typ die Funktion hat:

```
wirksam(folder_split) = info.folder_split and has_feature(info, Feature.FOLDER_SPLIT)
wirksam(hotfolder)    = info.hotfolder    and has_feature(info, Feature.FOLDER_SPLIT)
```

(`protect_files` schließt beides wie bisher zusätzlich aus.)

## 4. Datenmodell und Code

**Migration:** `catalog_info.kind text NOT NULL DEFAULT 'mixed'` mit
`CHECK (kind IN ('generative', 'photo', 'mixed'))`. Bestehende Kataloge werden zu `mixed`,
an ihrem Verhalten ändert sich also nichts. Den passenden Typ stellt man danach im
Katalogdialog ein.

**`src/yamm/shared/catalog_profile.py`** (neu):

```python
class CatalogKind(StrEnum):
    GENERATIVE = "generative"
    PHOTO = "photo"
    MIXED = "mixed"


class Feature(StrEnum):
    PROMPTS = "prompts"
    FOLDER_SPLIT = "folder_split"
    GIFJOIN = "gifjoin"
    EXIF_FILTERS = "exif_filters"
    RAW = "raw"


FEATURES: Final[Mapping[CatalogKind, frozenset[Feature]]] = {
    CatalogKind.GENERATIVE: frozenset({Feature.PROMPTS, Feature.FOLDER_SPLIT, Feature.GIFJOIN}),
    CatalogKind.PHOTO: frozenset({Feature.EXIF_FILTERS, Feature.RAW}),
    CatalogKind.MIXED: frozenset(Feature),
}


def has_feature(catalog: Catalog, feature: Feature) -> bool: ...
```

- `Catalog` (Dataclass in `catalogs.py`) bekommt `kind: CatalogKind = CatalogKind.MIXED` und
  die Eigenschaft `features: frozenset[Feature]`. `_OPTIONS["kind"] = "mixed"`, damit ein
  noch nicht migrierter Katalog als `mixed` gelesen wird (wie die übrigen Optionen).
- `CatalogManager.create(kind=…)` und `update(kind=…)`. Ein unbekannter Wert ergibt einen
  `CatalogError` (HTTP 422).
- Nirgends im Code steht `catalog.kind == …` außerhalb von `catalog_profile.py`. Alle
  Abfragen gehen über `has_feature`. Braucht man später einzelne Schalter je Katalog,
  ändert sich nur diese Datei.

## 5. Backend

**Abhängigkeit** in `deps.py`:

```python
def require_feature(feature: Feature) -> Callable[[AppState], None]:
    """Refuse the request (403) unless the catalog in use has ``feature``."""
```

Die Antwort ist 403, wie heute bei `check_split_allowed`, mit der Meldung
`catalog 'Fotos' (Fotografie) does not offer prompts (catalog type)`.

| Stelle | Ohne die Funktion |
|---|---|
| `folder_import.py` (Import, Ordnerüberwachung) | `import_prompts` wird übersprungen, `progress.prompts` bleibt 0. Kein Fehler. |
| `POST /api/import/prompts` (`manage_api.py`) | 403 (`prompts`) |
| `POST /api/captions/prompts` (Umwandeln) | 403 (`prompts`) |
| `POST /api/captions/jobs`, `/tags`, `/topics`, `/prompts` | 403 (`captioner`); `GET /api/captions/status` meldet `available: false`, `offered: false`. |
| Tag-Vorschläge (`/api/search/tag-suggestions…`), Themen (`/api/search/clusters`) | ohne die gespeicherten Vorschläge des Bildmodells (`captioner`); „Vorschläge übernehmen“ 403. Gespeicherte Vorschläge bleiben in der Datenbank. |
| Captioner-Jobs (`captioner/jobs.py`) | `use_prompt` wird als `False` behandelt (`prompts`). |
| `GET /api/prompts…`, Prompt-Felder in `FilterIn`, Export | unverändert (lesend) |
| `check_split_allowed` (`files_api.py`) | 403 wie bisher, die Abfrage nutzt die wirksame Option (Abschnitt 3). |
| Hotfolder in `watch_api.py` | Ordner namens `hotfolder` werden wie normale Ordner importiert (wirksame Option). |
| GIF-Join-Router (`gifjoin_api.py`) | `require_feature(Feature.GIFJOIN)` zusätzlich zu `enabled`, `GET /status` meldet `enabled: false`. |
| `prompt_manager` und `captioner` (Router-Fabriken) | bekommen die Abfrage als Abhängigkeit übergeben, damit sie nichts vom Katalog wissen müssen (wie `get_session`). |

`exif_filters` sperrt im Backend nichts: Die Filterfelder sind lesend und schaden in keinem
Katalog. `raw` regelt der RAW-Import selbst: In Katalogen ohne `raw` gelten RAW-Dateien
nicht als Mediendateien.

Datei-Operationen (Verschieben, Löschen, Papierkorb, `relocate`) behandeln Prompt-JSONs in
**jedem** Typ wie bisher. Liegen in einem Foto-Katalog doch Sidecars, müssen sie
mitwandern.

## 6. API

- `GET /api/catalogs`: `CatalogOut` bekommt `kind: "generative" | "photo" | "mixed"` und
  `features: string[]` (vom Server berechnet, damit das Frontend die Zuordnung nicht
  doppelt führt).
- `POST /api/catalogs` und `PATCH /api/catalogs/{database}` nehmen `kind` an.
- Neue Filterfelder für `exif_filters` in `FilterIn` (gleich in jedem Typ, siehe oben):
  `focal_from`/`focal_to` (mm), `aperture_from`/`aperture_to` (f-Zahl), `iso_from`/`iso_to`,
  `exposure_from`/`exposure_to` (Sekunden). Alle Grenzen sind inklusiv, `None` bedeutet
  offen. Die Spalten gibt es schon, es ist keine Migration nötig. Die Filterbeschreibung in
  `filters.py` und die gespeicherten Filter (`saved_filters.py`) bekommen die neuen Felder.
- `GET /api/cameras` liefert
  zusätzlich die vorkommenden Bereiche (min/max) von Brennweite, Blende, ISO und
  Belichtung als Grenzen für die Eingabefelder.

## 7. Oberfläche

**`catalog.ts`**: `useFeature(feature: Feature): boolean` liest `features` aus
`ActiveCatalog`. `useFolderSplit()` nutzt dazu die wirksame Option.

| Stelle | Ohne die Funktion |
|---|---|
| `ModeTabs`: Tab „Prompts“ | fehlt (`prompts`). Ein offener Tab bzw. Link `#prompts` springt zum Katalog. |
| `FilterBar`: Prompt-Text, Prompt-Hash, „mit/ohne Prompt“, „mit/ohne Vorschlag“ | fehlen (`prompts`). Ein gespeicherter Filter mit diesen Feldern zeigt seine Chips weiter an, damit man sie entfernen kann. |
| `PromptPanel`, `PromptSuggestions`, `ConvertDialog`, `UnlinkedPrompts` | erscheinen nicht (`prompts`) |
| `CaptionDialog`: „Prompt als Hinweis“ | fehlt (`prompts`) |
| `ImportControls`: „Prompts einlesen“ | fehlt (`prompts`) |
| `FolderActions`/`SplitDialog`, Hotfolder-Hinweis in `WatchPanel` | wie bisher über `useFolderSplit()` |
| `SelectionBar`: „GIFs zusammenführen“ | fehlt (`gifjoin`) |
| `SelectionBar`: „Beschreiben“, `CaptionDialog`, Themennamen in `TopicsView`, `PromptSuggestions` | fehlen (`captioner`) |
| `FilterBar`: Kamera, Objektiv, neue Bereiche | fehlen (`exif_filters`). In `photo` und `mixed` stehen sie in einer aufklappbaren Gruppe „Aufnahme“. |

`ExifOverlay` und die Aufnahmedaten im Infobereich bleiben in allen Typen sichtbar, denn
das ist Anzeige, kein Filter.

**Katalogdialog** (Detailansicht eines Katalogs, `CatalogDialog.tsx`):

- Oben steht die Auswahl **„Katalogtyp“** mit drei Knöpfen: „KI-Bilder“, „Fotografie“,
  „Gemischt“. Darunter erklärt eine Zeile, was der Typ ein- und ausblendet.
- Die Schalter „Ordner aufteilen“ und „Hotfolder“ sowie „Bilder je Ordner“ erscheinen nur,
  wenn der Typ `folder_split` hat. Sind sie bei einem Wechsel nach „Fotografie“
  eingeschaltet, steht dort: „Bleibt gespeichert, wirkt in diesem Katalogtyp nicht.“
- Wechselt man von einem Typ mit Prompts zu „Fotografie“, fragt der Dialog einmal nach:
  „Der Katalog enthält n Prompts. Sie bleiben gespeichert, werden aber nicht mehr angezeigt
  und neue Sidecars nicht mehr gelesen.“
- Beim Anlegen eines Katalogs ist der Typ Pflicht. Vorbelegt ist „Gemischt“.
- In der Katalogliste und im `CatalogSwitcher` steht neben dem Namen ein kleines Zeichen
  für den Typ (z. B. ✦ für KI-Bilder, ◉ für Fotografie, nichts für Gemischt).

## 8. Kommandozeile

- `yamm-catalog create … --kind generative|photo|mixed` (Vorgabe `mixed`).
- `yamm-catalog set … --kind …`.
- `yamm-catalog list` zeigt den Typ als Spalte.
- `yamm-prompts-import` bricht in einem Katalog ohne
  `prompts` mit einer Meldung ab. Mit `--force` läuft er trotzdem.

## 9. Nicht Teil davon

- **RAW-Dateien** bekommen eine eigene Spezifikation (`specs/raw.md`): Extra `raw` mit
  `rawpy`/LibRaw, das eingebettete JPEG-Vorschaubild als Thumbnail, eine Lightbox-Version
  wie bei TIFF/PSD, RAW+JPEG als ein Katalogeintrag und XMP-Sidecars nach Darktable-Art.
  Diese Spezifikation legt nur fest, dass `raw` eine Funktion des Typs ist.
- Keine einzelnen Funktionsschalter je Katalog (das war Vorschlag 2). Der Weg dahin bleibt
  über `has_feature` offen.
- Kein Verschieben von Bildern zwischen Katalogen beim Typwechsel und kein Aufräumen von
  Prompt-Daten. Das macht weiterhin die Datenbankwartung.
- GPS und Karte.

## 10. Tests

- `catalog_profile`: jede Kombination aus `CatalogKind` und `Feature` gemäß der Tabelle,
  `mixed` hat alle Funktionen.
- `read_catalog`: ein Katalog ohne die Spalte `kind` wird als `mixed` gelesen.
  `update(kind="foo")` ergibt einen `CatalogError`.
- Wirksame Optionen: `photo` mit `folder_split=True` → `check_split_allowed` ergibt 403,
  ein Ordner `hotfolder` wird normal importiert.
- Ordner-Import in einem `photo`-Katalog mit Sidecars: Es werden keine Prompts angelegt,
  die Bilder schon.
- API: `POST /api/import/prompts`, `POST /api/captions/prompts` und GIF-Join ergeben in
  `photo` 403. `GET /api/prompts` und ein Filter mit `has_prompt` ergeben 200.
- Captioner-Job mit `use_prompt=True` in `photo` übergibt keinen Prompt an das Modell.
- Neue EXIF-Filter: Grenzen inklusiv, offene Grenzen, Bilder ohne Wert fallen bei einer
  gesetzten Grenze heraus.
- Frontend (vitest): Tab „Prompts“ und Prompt-Filter fehlen bei `features` ohne `prompts`.
  Ein Chip aus einem gespeicherten Filter bleibt sichtbar.
- E2E: Typ im Katalogdialog auf „Fotografie“ stellen → Tab „Prompts“ verschwindet, die
  Gruppe „Aufnahme“ erscheint. Zurück auf „Gemischt“ → die Prompts sind wieder da.

## 11. Umsetzung in Schritten

1. Migration `catalog_kind`, `catalog_profile.py`, `Catalog.kind`/`features`,
   `CatalogManager`, `yamm-catalog --kind`, `CatalogOut`.
2. Sperren im Backend (Abschnitt 5) und `useFeature` mit dem Ausblenden im Frontend
   (Abschnitt 7).
3. Katalogdialog: Auswahl des Typs, Rückfrage, Zeichen in Liste und Umschalter.
4. Neue EXIF-Filter (API, `FilterBar`-Gruppe „Aufnahme“).
5. RAW nach `specs/raw.md`.

Wie jede Migration geht auch `catalog_kind` erst mit einem Release in die echten Kataloge.
