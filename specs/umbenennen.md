# Umbenennen: einheitliche Dateinamen mit Vorschau

Stand 2026-12-15 (nach YAMM 0.84.0), abgestimmt, noch nicht umgesetzt. Wunsch: „analysiere die
Dateinamen und mache dir Gedanken wie diese vereinheitlicht werden können. dabei können dann
auch duplikate entstehen die eine entsprechende Regel benötigen z.b eine Nummerierung“.

## 1. Ausgangslage (gemessen an `yamm_gross`, 75.408 Dateien)

| Merkmal | Dateien | Anteil |
|---|---:|---:|
| Wörter mit `_` getrennt | 49.728 | 66 % |
| Nummer am Ende, meist eine Post-ID (`-466832`, `_4230904`) | 28.435 | 38 % |
| Leerzeichen im Namen | 27.703 | 37 % |
| `_` und Leerzeichen gemischt (`lara_croft rastafariansfm tomb_raider-192845`) | 15.952 | 21 % |
| Artist steht im Ordner **und** im Dateinamen | 10.894 | 14 % |
| Großbuchstaben | 9.876 | 13 % |
| md5-Hash im Namen (553 bestehen nur daraus) | 6.238 | 8 % |
| Nur Ziffern oder Hex, keine Wörter (`01.png`, `58dd180ebb9f…_004`) | 8.278 | 11 % |
| Windows-Kopiezähler `(12)` | 2.384 | 3 % |
| Füllwörter `_VP8`, `webm`, `final` | 2.206 | 3 % |
| Länger als 80 Zeichen | 2.177 | 3 % |
| Endung `jpeg` statt `jpg` / Endung groß (`JPG`, `PNG`, `MP4`) | 4.817 / 19 | |
| Punkt am Anfang (`.webm-304194.webm`) | 353 | |

Zwei Wege wurden durchgerechnet, beide je Ordner:

- **A, den alten Namen bereinigen:** 16.192 Dateien in 4.244 Gruppen heißen danach wie eine
  andere Datei im selben Ordner (größte Gruppe 216). 1.043 Namen bleiben leer, 11.162 bleiben
  unverändert.
- **B, den Namen aus den Tags bilden** (`serie_person_artist`): 73.009 Dateien kollidieren
  (größte Gruppe 2.440), 8.357 haben keinen Tag. Titel wie „faint gangbang“ und die
  Seitenfolge `p0`, `p1`, `01` … gingen verloren.

**Entscheidung: Weg A.** Die Tags dienen nur als Ersatz, wenn vom alten Namen nichts übrig
bleibt (§ 3.4). Was die Tags wissen, steht ohnehin im Katalog.

## 2. Ziel und Grenzen

- Für einen gewählten Ordner (mit oder ohne Unterordner) werden neue Namen nach festen
  Regeln **vorgeschlagen**. Man sieht alle Änderungen und Kollisionen in einer **Vorschau**
  und kann einzelne Dateien ausnehmen oder ihren Namen von Hand ändern. Erst „Umbenennen“
  ändert Dateien.
- Umbenannt werden nur **Katalogbilder** (Bilder, Videos, PDF, PSD) samt ihren Sidecars.
  Dateien, die nicht im Katalog sind, bleiben, wie sie sind, zählen aber bei Kollisionen mit
  (§ 3.5).
- Ordnernamen werden nicht angefasst. Das kann die Ordneransicht schon.
- Mit Dateischutz wird abgelehnt (HTTP 409), wie beim Verschieben.
- Gilt in jedem Katalogtyp. Nur der Schritt „Artist entfernen“ (§ 3.2) braucht Namensregeln
  (`name_tags`). Ohne sie entfällt er.

## 3. Regeln

Die Regeln sind reine Funktionen ohne Datenbank (`apps/thumbnail_viewer/naming.py`), wie
`name_tagger/matching.py`, und so einzeln testbar.

### 3.1 Form

1. Unicode → ASCII (NFKD, Akzente fallen weg: `é` → `e`). Zeichen ohne ASCII-Entsprechung
   (`／`, Kyrillisch, Japanisch) werden Trennzeichen.
2. Alles klein.
3. Jede Folge von Zeichen außer `a-z0-9` wird **ein** `_`; `_` am Anfang und Ende fällt weg.
4. Endung: klein; `jpeg` → `jpg`, `mpeg` → `mpg`, `tiff` → `tif`. Sonst bleibt sie (kein
   Umwandeln von Formaten).

### 3.2 Entfernen

Auf den Wörtern nach § 3.1 (Teile zwischen `_`), in dieser Reihenfolge:

| Was | Erkennung | Beispiel |
|---|---|---|
| md5 / sha1 | ein Wort aus 32 bzw. 40 Hex-Zeichen | `alice_3228e2c8…ec32f1` → `alice` |
| uniqid / langer Hex-Wert | 12–13 Hex-Zeichen mit mindestens einer Ziffer | `…insertion_5feba7e4730a6` |
| Post-ID | letztes Wort aus 5–9 Ziffern | `ellie_the_last_of_us_276295` → `ellie_the_last_of_us` |
| Artist | ein oder mehrere Wörter, die den Artist des Ordners ergeben (Namensregel mit Ebene Artist, auch jeder `aka`-Name). Ein Artist, der nur als Tag bekannt ist, bleibt im Namen. | `…_pestilencesfm_…` unter `artists/pestilencesfm` |
| Füllwörter | `vp8`, `vp9`, `webm`, `mp4`, `final`, `copy`, `kopie`, `small`, `hd`, `1080p`, `sfm`, `patreon` als ganzes Wort | `doa_vp8` → `doa`, `starwars_2015_001_b_small` → `starwars_2015_001_b` |
| Kopiezähler | `(n)` am Ende des **alten** Namens, vor § 3.1 | `a (83)` → `a` + Merker für § 3.5 |

Ob Post-IDs und Hashes entfernt werden, sind zwei Schalter der Vorschau, beide an. Der alte
Name bleibt gespeichert (§ 5), die Quelle ist also nicht verloren.

Ein Kopiezähler wird nicht einfach weggeworfen: Die Zahl bestimmt die Reihenfolge in § 3.5,
sodass `a (2)` vor `a (10)` kommt.

### 3.3 Behalten

- Titelwörter, auch wenn sie Zahlen enthalten (`gargoyles_2014`, `nov20_02`).
- Seitennummern und Folgen: `p0`, `p12`, `01`, `cam_3`, `angle2`. Sie tragen die Reihenfolge
  einer Reihe.
- Zahlen mit weniger als 5 Ziffern am Ende.

### 3.4 Leere Namen

Bleibt nach § 3.2 nichts übrig (1.043 Dateien, z. B. reine md5-Namen in `hentai/002_pure`),
dann wird der Name gebildet aus:

1. den Tags des Bildes: Serie, dann Person (je höchstens zwei, alphabetisch),
   `resident_evil_jill_valentine`;
2. sonst dem Ordnernamen nach § 3.1 (`002_pure` → `pure`; eine führende Ordnernummer fällt weg);
3. sonst `bild` bzw. `video`.

### 3.5 Gleiche Namen: Nummerierung

- Gruppen bilden: alle Dateien eines Ordners, deren neuer Name ohne Endung **gleich** ist,
  ohne Rücksicht auf Groß-/Kleinschreibung (`/mnt/d` ist NTFS und unterscheidet sie nicht).
- Eine Gruppe aus einer Datei bekommt keine Nummer.
- Eine Gruppe aus mehreren bekommt **für jede Datei** einen Zähler, mit `-` angehängt:
  `lara_croft_tomb_raider-001.jpg`, `…-002.jpg`. Der Bindestrich trennt den Zähler von Zahlen,
  die zum Namen gehören (`cam_2-001`). Er kommt in Namen nach § 3.1 sonst nicht vor, ein Name
  mit `-NNN` am Ende ist also immer von YAMM nummeriert.
- Breite: mindestens 3 Stellen, mehr erst ab 1.000 Dateien in einer Gruppe.
- Reihenfolge: natürliche Sortierung der alten Namen (`p2` vor `p10`, `a (2)` vor `a (10)`),
  dann Aufnahmedatum, dann Bild-Id. So bleiben Seitenfolgen erhalten.
- **Formatvarianten** (gleicher alter Stamm, andere Endung: `foo.jpg` + `foo.png`, 231 Dateien)
  sind **eine** Datei für die Gruppe: Sie behalten einen gemeinsamen Stamm und denselben
  Zähler, weil sie sich Sidecars teilen.
- Gezählt wird gegen alles, was im Ordner liegt: Dateien außerhalb des Katalogs, Sidecars und
  Unterordner. Ist `-001` dort vergeben, geht es mit der nächsten freien Nummer weiter.

### 3.6 Länge

Der Stamm wird bei 80 Zeichen an einer Wortgrenze gekürzt (1.101 Dateien sind danach noch
länger), vor der Nummerierung. Dadurch neu entstehende Gleichheiten nummeriert § 3.5.

### 3.7 Stabil bei wiederholtem Lauf

Ein zweiter Lauf auf denselben Ordner darf nichts ändern:

- Ein Name, der schon die Zielform hat (`^[a-z0-9]+(_[a-z0-9]+)*(-\d{3,})?\.[a-z0-9]+$`) und
  den § 3.2 nicht kürzt, bleibt, wie er ist.
- Neue Dateien in einer schon nummerierten Gruppe bekommen die nächste freie Nummer. Die
  vorhandenen werden **nicht** neu durchgezählt, auch wenn eine Lücke entstanden ist.
- Kommt zu einer Einzeldatei `foo.jpg` eine zweite hinzu, wird `foo.jpg` zu `foo-001.jpg` und
  die neue zu `foo-002.jpg`. Das ist die einzige Umbenennung einer schon einheitlichen Datei,
  und die Vorschau zeigt sie.

## 4. Sidecars und Katalog

- Mit dem Bild werden umbenannt: `name.ext.xmp`, `name.ext.json` und, wenn kein anderes Bild
  den Stamm teilt, `name.xmp`, `name.json`, `name.info.json` (`removal.sidecars_of`). Ein
  Sidecar mit dem Stamm wird umbenannt, sobald alle Bilder dieses Stamms denselben neuen
  Stamm bekommen (Formatvarianten, § 3.5).
- Katalog: in einer Transaktion über `relocate.relocate_files` (Pfade von Bild, Original,
  Begleitdatei, entfernten Dateien, Embeddings, Upscale-Ergebnissen, Prompts). Thumbnails
  hängen an der Bild-Id und bleiben gültig. Zugewiesene Namens-Tags (`catalog_name_tags`)
  hängen an der Bild-Id und bleiben ebenfalls.
- Reihenfolge auf der Platte wie bei `splitting.py`: zuerst alles auf eindeutige temporäre
  Namen im selben Ordner (`.yamm-rename-<n>-<alter Name>`), dann auf die Zielnamen. So gehen
  Tausch (`a` → `b`, `b` → `a`) und Änderungen nur der Groß-/Kleinschreibung auf NTFS. Scheitert
  ein Schritt oder lehnt der Katalog ab, wird der Ordner zurückbenannt. Gearbeitet wird je
  Ordner, ein Fehler stoppt nur diesen.
- Ordnerüberwachung und Hotfolder sehen nach dem Commit die neuen Pfade schon als
  Katalogbilder und importieren nichts doppelt. Die temporären Namen (`.yamm-rename-…`)
  überspringen Import und Überwachung ausdrücklich, damit ein Lauf dazwischen sie nicht als
  neue Bilder aufnimmt.
- Vorher läuft der Namens-Tagger für die betroffenen Bilder (falls `name_tags`), damit kein
  Tag aus einem alten Namen verloren geht.

## 5. Alter Name und Zurücknehmen

Neue Tabelle `catalog_renames` (Migration):

| Spalte | |
|---|---|
| `id` | |
| `run_id` | ein Lauf = eine Id |
| `image_id` | `ON DELETE SET NULL` |
| `old_path`, `new_path` | vollständige Pfade |
| `renamed_at` | |

- Der alte Name bleibt so auffindbar: Die Textsuche im Katalogfilter sucht auch in
  `old_path` (Dateiname), z. B. nach der md5 oder Post-ID.
- Die Bildinfo zeigt „Früher: `<alter Name>`“.
- **Zurücknehmen** eines Laufs (⚙ → Verlauf, eigener Abschnitt „Umbenennungen“) benennt jede
  Datei zurück, die noch ihren neuen Pfad hat und deren alter Name frei ist; die übrigen werden
  aufgelistet. Rückgängig im Sinne von `specs/rueckgaengig.md` (Strg+Z) ist es nicht, da es
  eine Dateiaktion ist.
- Die Einträge bleiben **dauerhaft**; die Wartung löscht sie nicht. Wird ein Bild mehrmals
  umbenannt, zeigt die Bildinfo den ersten alten Namen, die Suche findet alle.

## 6. Vorschau und Ablauf

**Aufruf:** Ordneransicht → Kontextmenü eines Ordners „Dateinamen vereinheitlichen …“, und
in der Katalogansicht für die Auswahl.

**Vorschau (Dialog, berechnet auf dem Server ohne Schreiben):**

- Kopf: Ordner, Schalter „mit Unterordnern“, „Post-IDs entfernen“, „Hashes entfernen“.
- Zahlen: geprüft, werden umbenannt, bleiben, nummeriert (Gruppen / Dateien), Probleme.
- Tabelle je Ordner gruppiert, mit Thumbnail, alter Name, neuer Name, Grund als kleine
  Marken (`Hash`, `Post-ID`, `Artist`, `Form`, `Nr.`, `aus Tags`, `gekürzt`). Filter: „nur
  Änderungen“, „nur nummerierte“, „nur aus Tags“.
- Jede Zeile hat ein Häkchen (ausnehmen) und einen editierbaren neuen Namen. Nach einer
  Änderung rechnet der Server die Nummerierung des Ordners neu.
- Probleme (Zeile rot, Umbenennen dieser Datei gesperrt): Datei fehlt, Ziel belegt durch
  einen Ordner, Name ungültig, Dateischutz.
- Ab 5.000 Zeilen wird seitenweise geladen.

**Ausführen:** „Umbenennen (n)“ startet einen Job `file-rename`, gebaut wie `file-move` in
`files_api.py`: abgelehnt, solange Upscales laufen; der Job plant beim Start neu, damit ein
inzwischen gelaufener Import mitzählt; Vorgaben aus der Vorschau (ausgenommen, von Hand
geändert) gelten weiter. ⟳ zeigt den Fortschritt je Ordner, abbrechbar zwischen Ordnern. Danach: „n umbenannt, m übersprungen“
und ein Link „Zurücknehmen“.

## 7. API und Werkzeug

- `POST /api/rename/preview` `{dir, recursive, drop_post_ids, drop_hashes, overrides:
  {image_id: name}, exclude: [image_id], offset, limit}` → `{counts, rows: [{image_id, folder,
  old, new, reasons, problem}]}`.
- `POST /api/rename` (gleicher Körper) → Job-Id. `GET /api/rename/runs`,
  `POST /api/rename/runs/{id}/revert`.
- `yamm-rename DIR [--recursive] [--keep-post-ids] [--keep-hashes] [--apply] [--catalog …]`:
  ohne `--apply` nur die Vorschau als Tabelle bzw. `--json`.

## 8. Entscheidungen (2026-12-15)

1. Post-IDs und Hashes werden standardmäßig entfernt (beide Schalter an, § 3.2).
2. Die Füllwortliste umfasst auch `small`, `hd`, `1080p`, `sfm`, `patreon` (§ 3.2).
3. Der Artist fällt nur weg, wenn der Ordner ihn nennt, nicht wenn er nur als Tag bekannt
   ist (§ 3.2).
4. `catalog_renames` bleibt dauerhaft (§ 5).
5. Der Zähler wird mit Bindestrich angehängt: `-001`, `-002`, … (§ 3.5).

## 9. Tests

- `naming.py`: jede Regel aus § 3 mit Beispielen aus § 1, Stabilität (§ 3.7: zweiter Lauf
  ändert nichts), Formatvarianten, Kollision mit fremder Datei, Breite ab 1.000, natürliche
  Sortierung, leere Namen aus Tags und Ordner.
- Integration: Umbenennen mit Sidecars, Prompt-Verknüpfung, Embedding-Pfad,
  Tausch von Namen, nur Groß-/Kleinschreibung, Abbruch rollt den Ordner zurück, Dateischutz
  lehnt ab, Zurücknehmen, Suche nach altem Namen.
- e2e: Vorschau öffnen, Zeile ausnehmen, Namen ändern, umbenennen, zurücknehmen.
