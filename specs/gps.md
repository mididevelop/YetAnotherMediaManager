# GPS: Aufnahmeort lesen, zeigen und verwalten

Stand 2026-12-26 (YAMM 0.112.0). Wunsch: In Foto-Katalogen den Aufnahmeort der Bilder
nutzen. YAMM soll ihn aus den Dateien lesen, auf einer Karte zeigen und von Hand setzen
oder löschen können. Ortsnamen werden offline ermittelt, keine Koordinate verlässt das Haus.
Entschieden am 2026-12-26: Karte mit Leaflet und OSM-Kacheln (Kachelserver einstellbar),
Ortsnamen offline aus GeoNames, Ort von Hand setzen und löschen. Nicht enthalten: GPX-Tracks,
Umkreis-Filter in der Filterleiste und GPS beim Weitergeben weglassen.

## 1. Ausgangslage

- `shared/exif.py` liest Datum, Kamera, Objektiv und Belichtung, aber nicht den GPS-IFD
  (`0x8825`). `shared/raw.py` (exifread) liest die GPS-Tags ebenfalls nicht.
- Darktable speichert `images.longitude`, `latitude` und `altitude`. Der Import übernimmt
  sie nicht.
- `catalog_images` hat keine Spalten für den Ort. Export (XMP, JSON) und Austausch geben
  keinen Ort mit.
- Das Frontend hat keine Kartenbibliothek.

## 2. Funktion `gps`

Neue Funktion `Feature.GPS` für die Typen `photo` und `mixed`, nach den Regeln von
`specs/katalogtyp.md`:

- **Lesen und Speichern geschieht in jedem Katalog.** Import, Darktable-Import und die
  einmalige Nachlese der Katalogprüfung schreiben die Spalten immer, so wie sie es bei Kamera
  und Objektiv tun. Wechselt ein Katalog zu `photo`, ist der Ort also schon da.
- **Ohne die Funktion** blendet die Oberfläche Karte, Ortsangaben und „Ort setzen“ aus.
  `PUT /api/gps/location` antwortet mit 403. Lesende Endpunkte bleiben erlaubt.

## 3. Datenmodell

Migration auf `catalog_images`:

| Spalte | Typ | Bedeutung |
|---|---|---|
| `gps_latitude` | `float` | Breite in Grad (WGS84, Süden negativ) |
| `gps_longitude` | `float` | Länge in Grad (Westen negativ) |
| `gps_altitude` | `float` | Höhe in m über dem Meeresspiegel (`NULL`: unbekannt) |
| `gps_source` | `varchar(16)` | `exif`, `darktable`, `exchange` oder `user`; `NULL`: noch nie gelesen |

`CHECK`-Bedingungen: Breite zwischen −90 und 90, Länge zwischen −180 und 180. Breite und
Länge sind entweder beide gesetzt oder beide `NULL`. Ein Teilindex auf
`(gps_latitude, gps_longitude) WHERE gps_latitude IS NOT NULL` dient der Karte.

`gps_source = 'user'` mit `NULL`-Koordinaten heißt **von Hand gelöscht**. Weder ein
wiederholter Darktable-Import noch die Nachlese bringen diesen Ort zurück. Das entspricht
`""` bei den Textfeldern.

`models.GPS_FIELDS = ("gps_latitude", "gps_longitude", "gps_altitude")`.

## 4. Lesen

**`shared/geo.py`** (ohne Datenbank, ohne Netz):

- `GeoPoint(latitude, longitude, altitude=None)` mit Prüfung der Wertebereiche.
- `from_dms(values, ref)` wandelt EXIF-Werte (Grad, Minuten, Sekunden als Rationals; Ref
  `N`/`S`/`E`/`W`) in Dezimalgrad um. `0/0` sowie Breite und Länge zugleich 0 (viele Kameras
  ohne Empfang schreiben das) gelten als „kein Ort“.
- `parse_point(text)` liest eingegebene Koordinaten: `48.137, 11.575`, `48,137 11,575`,
  `48°8'13.2"N 11°34'30"E` und Google-Maps-Links (`@48.137,11.575` oder `q=48.137,11.575`).
- `xmp_coordinate(value, positive, negative)` und `from_xmp_coordinate(text)` lesen und
  schreiben das XMP-Format `48,8.2200N`.

**EXIF** (`exif.exif_gps(img)`): GPS-IFD `0x8825`, Tags 1–6 (`GPSLatitudeRef`,
`GPSLatitude`, `GPSLongitudeRef`, `GPSLongitude`, `GPSAltitudeRef`, `GPSAltitude`).
`ExifInfo` bekommt die drei Felder. **RAW** (`raw._exifread`): dieselben Tags über
`GPS GPSLatitude` usw. **Videos** (`video.probe`): Das Metadatum `location` bzw.
`com.apple.quicktime.location.ISO6709` im Format ISO 6709 (`+48.1371+011.5754+520.000/`).

Ein RAW+JPEG-Paar nimmt den Ort der RAW-Datei. Hat diese keinen, nimmt es den Ort des JPEG,
und zwar immer alle drei Werte gemeinsam.

**Darktable:** `IMAGES` liest `longitude`, `latitude` und `altitude`. NaN und `NULL` gelten
als unbekannt. Ein wiederholter Import füllt den Ort nur, wenn `gps_source IS NULL`.

**Nachlese:** Einmal je Katalog (Marker `.gps-<db>` im Cache, wie `lens_marker`) liest die
Katalogprüfung den Ort aller Bilder und Videos mit `gps_source IS NULL` aus der Datei. Wird
ein Ort gefunden, setzt sie die Spalten und `gps_source = 'exif'`. Fortschritt:
`located` („N Aufnahmeorte aus den Dateien gelesen“).

## 5. Verwalten (`gps_api.py`, `/api/gps`)

| Endpunkt | Wirkung |
|---|---|
| `POST /api/gps/points` `{filter}` | `[[id, lat, lon], …]` aller Bilder des Katalogfilters mit Ort, Serien nicht gestapelt (lesend, höchstens 200 000) |
| `POST /api/gps/paths` `{image_ids}` | Pfade dieser Bilder, damit die Karte sie im Katalog zeigen kann |
| `POST /api/gps/parse` `{text}` | eingegebene Koordinaten lesen (`parse_point`; 422 mit deutscher Meldung) |
| `PUT /api/gps/location` `{image_ids, latitude, longitude, altitude}` | Ort setzen (`latitude = null`: löschen), `gps_source = 'user'`, rückgängig machbar; 403 ohne `gps` |
| `GET /api/gps/place?lat=&lon=` | nächster Ort aus GeoNames (`null` ohne Daten) |
| `GET /api/gps/status` | `offered`, `located`, `geonames` (geladen, Anzahl Orte), `tile_url`, `tile_attribution` |
| `POST /api/gps/geonames` | GeoNames herunterladen (etwa 10 MB, wenige Sekunden, in der Anfrage selbst); 403 ohne `gps` |

Das Setzen geht als `edit` in `catalog_undo` ein. `undo.FIELDS` umfasst dafür die drei
GPS-Felder und `gps_source`. Die vier Felder werden **nur gemeinsam** zurückgesetzt: Hat sich
eines davon seither geändert, bleibt der Ort, wie er ist (das Bild zählt als übersprungen).
Im Verlauf heißt der Eintrag „Ort“.

Der Ort gehört zu den Metadaten, nicht zur Datei. Dateischutz sperrt das Setzen deshalb
nicht, und YAMM schreibt den Ort nie in die Bilddatei.

## 6. Ortsnamen offline (`shared/geonames.py`)

- Quelle: GeoNames `cities1000.zip` (Orte ab 1000 Einwohnern, etwa 160 000) und
  `admin1CodesASCII.txt` (Regionen), Lizenz CC BY 4.0. Die Oberfläche nennt die Quelle.
- `yamm-geonames download` bzw. „Ortsnamen laden“ im Ort-Dialog lädt sie einmal nach
  `<Gps> GeoNamesDir` (Vorgabe `<CacheDir>/geonames`) und behält nur `places.tsv`. Ohne
  Download gibt es keine Ortsnamen, alles andere funktioniert. `yamm-geonames lookup LAT
  LON` nennt den nächsten Ort im Terminal.
- GeoNames führt große Städte unter ihrem englischen Namen (`Munich`), die meisten Orte
  unter dem örtlichen. Regionen heißen wie in `admin1CodesASCII` (`Bavaria`).
- Die Suche läuft im Speicher: ein Raster aus 1°-Zellen, darin der nächste Ort nach
  Großkreisabstand. Weiter als 50 km entfernte Orte zählen nicht (offenes Meer).
  Das Ergebnis enthält Ort, Region, Ländercode und Abstand. Den Ländernamen setzt das
  Frontend mit `Intl.DisplayNames` auf Deutsch.
- Ortsnamen werden **nicht gespeichert**. Sie folgen damit immer den Koordinaten.

## 7. Karte (Frontend)

- **Leaflet** (`leaflet`, eigener Chunk, erst beim Öffnen einer Karte geladen), Kacheln von
  `<Gps> TileUrl` (Vorgabe `https://tile.openstreetmap.org/{z}/{x}/{y}.png`) mit
  `<Gps> TileAttribution`. Der Browser lädt
  die Kacheln, der Kachelserver sieht also den Kartenausschnitt, aber keine Bilder.
- **Tab „Karte“** (nur mit `gps`): zeigt die Bilder des Katalogfilters mit Ort. Nahe Punkte
  werden zu Gruppen mit Anzahl zusammengefasst (eigenes Raster in Bildschirmpixeln,
  `geoClusters.ts`, ohne Datenbank testbar). Ein Klick auf eine Gruppe zoomt hinein, ab
  Zoom 16 zeigt er ihre Bilder. Ein Klick auf einen Einzelpunkt zeigt das Vorschaubild,
  „Im Katalog zeigen“ öffnet es. „Im Ausschnitt im Katalog zeigen“ zeigt alle sichtbaren
  Bilder im Katalog (über `paths`, höchstens 20 000). Die Seitenleiste des Katalogs
  (Tags, Ordner) filtert auch die Karte.
- **Infobereich und Lightbox:** Koordinaten, Höhe, Ortsname, Quelle („von Hand“) und ein
  Link zu OpenStreetMap.
- **„📍 Ort setzen…“** in der Auswahlleiste und im Kontextmenü (nur mit `gps`): Dialog mit
  Karte. Ein Klick in die Karte setzt den Punkt. Man kann auch Koordinaten oder einen
  Maps-Link einfügen oder den Ort eines anderen Bildes übernehmen. „Ort löschen“ entfernt
  ihn. Die Meldung danach bietet „Rückgängig“ an, Strg+Z geht auch.

## 8. Weitergeben

- **XMP-Export:** `exif:GPSLatitude`, `exif:GPSLongitude` (Format `48,8.2200N`),
  `exif:GPSAltitude` (Rational) und `exif:GPSAltitudeRef`. Liest YAMM einen Sidecar beim
  Import, übernimmt es einen Ort daraus, wenn die Datei selbst keinen hat.
- **JSON-Export:** `"location": {"latitude", "longitude", "altitude", "source"}` oder `null`.
- **Austausch:** Das Manifest trägt `location` mit. Ein neues Bild übernimmt den Ort
  (`gps_source = 'exchange'`), ein vorhandenes nur, wenn es keinen hat und keinen von Hand
  gelöschten.

## 9. Umsetzung

Alle Schritte umgesetzt (2026-12-26): Migration `b8d0f2a4c679`, `shared/geo.py`,
`shared/geonames.py`, `thumbnail_viewer/locations.py`, `gps_api.py`; Frontend `geo.ts`,
`api/gps.ts`, `GeoMap.tsx`, `MapView.tsx`, `LocationDialog.tsx`, `LocationLine.tsx`. Tests:
`tests/shared/test_geo.py`, `test_geonames.py`, `tests/integration/test_gps.py`,
`tests/e2e/viewer/test_map.py`, `geo.test.ts`.
