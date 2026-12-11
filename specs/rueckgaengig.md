# Rückgängig für Änderungen an Katalogbildern

Stand 2026-12-11 (YAMM 0.75.0). Umgesetzt; die Entscheidungen stehen in Abschnitt 10.

## 1. Ausgangslage

- Bewertung, Abgelehnt, Farbmarken, Texte (Titel, Beschreibung, …), Tags und das Entfernen
  aus dem Katalog wirken auf beliebig große Auswahlen (bis 10 000 Bilder je Anfrage). Ein
  falscher Filter oder ein Fehlklick lässt sich heute nur über eine Sicherung reparieren,
  und die nimmt alle späteren Änderungen mit zurück.
- Nach einer Aktion zeigt der Katalog einen Hinweis (`setNotice`, z. B. „Tags … an 812
  Bild(er) vergeben.“). Einen Knopf zum Zurücknehmen gibt es nicht.
- Beteiligte Endpunkte:

  | Aktion | Endpunkt | ändert |
  | --- | --- | --- |
  | Bewerten, Ablehnen, Farbmarken, Texte | `PATCH /api/catalog/images` (`edit_images`) | Spalten von `catalog_images` |
  | Tags vergeben / entfernen | `POST /api/catalog/tagging` | `catalog_image_tags` (Quelle `user`) |
  | Metadaten einfügen | `POST /api/catalog/images/paste` | beides |
  | Aus dem Katalog entfernen | `POST …/images/remove`, `…/images/remove-missing`, `…/folder/remove` (`_remove_where`) | löscht Zeilen von `catalog_images` samt allem, was per `ON DELETE CASCADE` daran hängt |

## 2. Ziel

Jede dieser Aktionen lässt sich zurücknehmen:

- direkt danach über „↶ Rückgängig“ im Hinweis oder mit **Strg+Z**,
- später über eine Liste der letzten Aktionen (**Verlauf**), solange der Eintrag nicht
  verfallen ist.

Zurücknehmen stellt den Zustand **vor der Aktion** wieder her, aber nur dort, wo seitdem
niemand etwas anderes geändert hat (Abschnitt 5). Spätere Änderungen gehen also nie
verloren.

## 3. Datenmodell (Migration)

Zwei Tabellen je Katalog:

```
catalog_undo
  id           bigint PK
  created_at   timestamptz NOT NULL DEFAULT now()
  action       varchar(16) NOT NULL   -- edit | tagging | paste | remove
  label        text NOT NULL          -- „Bewertung ★★★ für 812 Bilder“, wie der Hinweis
  images       integer NOT NULL       -- Anzahl betroffener Bilder
  undone_at    timestamptz NULL       -- gesetzt, sobald zurückgenommen
  result       jsonb NULL             -- Ergebnis des Zurücknehmens (wiederhergestellt / übersprungen)
  undo_group   varchar(64) NULL UNIQUE -- Schlüssel der Aktion aus der Oberfläche (Abschnitt 4)

catalog_undo_items
  undo_id      bigint NOT NULL REFERENCES catalog_undo ON DELETE CASCADE
  image_id     integer NOT NULL       -- kein FK: beim Entfernen gibt es die Zeile nicht mehr
  before       jsonb NOT NULL
  after        jsonb NULL             -- für „edit“, „tagging“, „paste“: der Stand danach
  PRIMARY KEY (undo_id, image_id)
```

Inhalt von `before` / `after` je Aktion:

- **edit, paste (Felder):** nur die Felder, die die Aktion **tatsächlich geändert** hat,
  z. B. `{"rating": 2}` → `{"rating": 4}`. Bilder, bei denen sich nichts geändert hat,
  bekommen keine Zeile.
- **tagging, paste (Tags):** unter `tags` in `before` die weggefallenen, in `after` die neuen
  Zuordnungen als Paare `[Pfad, Quelle]`, z. B. `{"tags": [["Ort|Paris", "user"]]}`; als
  Tag-Pfade, nicht als IDs, damit ein inzwischen umbenannter oder gelöschter Tag nicht ins
  Leere zeigt. Nur Zuordnungen, die wirklich neu sind bzw. wirklich wegfielen.
- **remove:** der vollständige Stand des Bildes:
  - die Zeile aus `catalog_images` (`to_jsonb`),
  - die Tag-Zuordnungen mit Quelle (`darktable` / `user`),
  - die Prompt-Verknüpfungen (`prompt_images`),
  - die Variantengruppe (`catalog_variants.group_id`),
  - der SigLIP-Vektor (`image_clip_embeddings`, als Text; ~1,5 KB je Bild), damit Suche,
    Geschmacksprofil und Themen nach dem Zurücknehmen nicht neu rechnen müssen.

  Der CNN-Vektor bleibt beim Entfernen ohnehin erhalten (er hängt am Dateipfad).
  Nicht gesichert werden Dinge, die sich neu erzeugen lassen: Tag-Vorschläge
  (`tag_proposals`), Prompt-Vorschläge (`prompt_suggestions`), Themen-Zuordnungen
  (`image_cluster_members`).

Größenordnung: Entfernen von 10 000 Bildern ≈ 10 000 × ~3 KB = ~30 MB, Bewerten von 10 000
Bildern ≈ 1 MB. Das ist vertretbar, solange Einträge verfallen (Abschnitt 7).

## 4. Aufzeichnen

Jede Aktion aus Abschnitt 1 schreibt ihren Eintrag **in derselben Transaktion** wie die
Änderung. Schlägt die Änderung fehl, gibt es keinen Eintrag, und umgekehrt.

- Die Endpunkte für Bearbeiten, Tags und Einfügen lesen vor und nach der Änderung den Stand
  der betroffenen Bilder (`undo.capture`); `undo.record_changes` speichert nur den
  Unterschied. Ändert sich nichts, entsteht kein Eintrag.
- `_remove_where` sichert die Bilder vor dem Löschen (`undo.record_removal`, ein
  `INSERT … SELECT` in der Datenbank). `remove-missing` und `folder/remove` laufen darüber
  und sind damit abgedeckt.
- **Schlüssel der Aktion:** Die Oberfläche schickt große Auswahlen in Teilen (je 5 000
  Bilder). Damit daraus ein Eintrag wird, hängt sie an jede Anfrage einer Aktion denselben
  Schlüssel als Query-Parameter `undo_group` (`[A-Za-z0-9_-]`, höchstens 64 Zeichen). Teile
  mit gleichem Schlüssel und gleicher Aktion landen im selben Eintrag. Die Antworten der
  Aktionen bleiben unverändert; der Hinweis kennt den Schlüssel selbst
  (`POST /api/catalog/undo/group/{schlüssel}`). Ohne Schlüssel (z. B. über die API) bekommt
  jede Anfrage ihren eigenen Eintrag.

## 5. Zurücknehmen

`POST /api/catalog/undo/{id}`: alles in einer Transaktion, danach `undone_at` und `result`
setzen.

**Felder (edit, paste):** Ein Feld wird nur dann auf `before` zurückgesetzt, wenn es noch
den Wert aus `after` hat. Hat jemand die Bewertung inzwischen wieder geändert, bleibt
seine Änderung stehen und das Bild zählt als „übersprungen“.

**Tags:** `tags_added` werden wieder entfernt, wenn die Zuordnung noch besteht.
`tags_removed` werden wieder vergeben; ein inzwischen gelöschter Tag wird dabei über seinen
Pfad neu angelegt (wie beim Vergeben).

**Entfernen:** Die Zeile wird mit **derselben id** wieder eingefügt, dazu Tags, Prompt-
Verknüpfungen, Variantengruppe und SigLIP-Vektor. Außerdem:

- Einträge in `catalog_removed_files` (und für Darktable-Bilder in `catalog_removed`)
  werden gelöscht, sonst hielte die Ordnerüberwachung die Dateien weiter für entfernt.
- **Gibt es den Pfad inzwischen wieder im Katalog** (neu importiert), wird das Bild
  übersprungen: zwei Einträge für dieselbe Datei darf es nicht geben.
- **Serie:** Gibt es die Serie nicht mehr (`prune_series` löst Serien mit weniger als zwei
  Bildern auf), kommt das Bild ohne Serie zurück. Danach läuft `prune_series` noch einmal.
- Ein Bild, dessen Datei inzwischen fehlt, kommt trotzdem zurück. Die nächste Prüfung
  markiert es wie gewohnt als fehlend.
- Thumbnails werden beim nächsten Anzeigen neu erzeugt (der Cache-Fix aus 0.72.5 sorgt
  dafür, dass der Browser sie holt).

**Reihenfolge:** Jeder Eintrag lässt sich einzeln zurücknehmen, auch ein älterer. Durch die
Prüfung in Abschnitt 5 überschreibt das nie eine spätere Änderung. Ein zurückgenommener
Eintrag kann nicht noch einmal zurückgenommen werden. Ein „Wiederholen“ (Redo) gibt es nicht.

- Die Ordnerüberwachung eines entfernten Ordners (`folder/remove`) kommt nicht zurück; sie
  lässt sich im Import-Dialog wieder einschalten.

**Antwort:** `{"id": 17, "action": "edit", "restored": 790, "skipped": 22, "image_ids": [...]}`;
die Oberfläche lädt danach die Ansicht neu.

## 6. API

- `GET /api/catalog/undo?limit=50` – die letzten Einträge, neueste zuerst: id, Zeit,
  Aktion, Text, Anzahl, ob schon zurückgenommen.
- `POST /api/catalog/undo/{id}` – zurücknehmen (Abschnitt 5). `409`, wenn schon
  zurückgenommen; `404`, wenn verfallen.
- `POST /api/catalog/undo/group/{schlüssel}` – den Eintrag einer Aktion der Oberfläche
  zurücknehmen (Abschnitt 4); `404`, wenn die Aktion nichts geändert hat.
- Bei Dateischutz des Katalogs gibt es keine Einschränkung: Rückgängig ändert nur
  Katalogdaten, keine Dateien.

## 7. Aufbewahrung

- Einträge verfallen nach 30 Tagen (`undo.KEEP_DAYS`) und über die neuesten 200 hinaus
  (`undo.KEEP_ENTRIES`). Feste Werte, keine Einstellung.
- Die Grenze von 200 hält jede neue Aufzeichnung ein. Die Frist räumt zusätzlich die
  Datenbank-Wartung ab (`db_maintenance.prune_undo` in `maintain`, neben `prune_embeddings`
  und `prune_removed_files`), ebenso `yamm-db prune`; `yamm-db status` zeigt die Größe der
  beiden Tabellen wie die übrigen.
- `yamm-reset` leert die Tabellen mit.

## 8. Oberfläche

- **Hinweis nach einer Aktion:** Der Hinweis nach einer Aktion zeigt „↶ Rückgängig“. Auch
  Bearbeitungen mehrerer Bilder (Bewertung, Farbmarken, Ablehnen über die Auswahlleiste)
  zeigen dafür jetzt einen Hinweis („Bewertung ★★★ – 812 Bilder.“). Ein Klick nimmt zurück und ersetzt den Hinweis durch das Ergebnis
  („812 Bilder zurückgesetzt“ bzw. „790 zurückgesetzt, 22 inzwischen geändert und
  übersprungen“).
- **Strg+Z** (nicht in Eingabefeldern) nimmt die **letzte eigene Aktion dieses
  Browserfensters** zurück, die noch nicht zurückgenommen ist (Schlüssel aus Abschnitt 4,
  im Speicher der Seite). Damit macht ein Strg+Z in einem zweiten Browserfenster nicht die
  Aktion des ersten rückgängig. Ist nichts mehr übrig, sagt der Hinweis das und verweist
  auf den Verlauf.
- **Verlauf:** neuer Eintrag im ⚙-Menü, „↶ Verlauf …“. Ein Dialog listet die Einträge aus
  `GET /undo` mit Zeit, Aktion, Text, Anzahl und Knopf „↶ Rückgängig“. Zurückgenommene
  sind ausgegraut.
- Nach jedem Zurücknehmen lädt die Ansicht neu.

## 9. Nicht Teil davon

- **Löschen in den Papierkorb** (Dateien werden verschoben) und alle anderen Dateiaktionen:
  Verschieben, Umbenennen, Aufteilen, Video ersetzen, PSD umwandeln, Hochskalieren. Dafür
  müssten Dateien zurückbewegt werden; das wäre ein eigener Entwurf.
- Tags selbst bearbeiten (umbenennen, zusammenführen, löschen), Serien bearbeiten,
  Sammlungen, Varianten markieren, Themen, Importe.
- Rückgängig über mehrere Kataloge hinweg oder über einen Katalogwechsel: Jeder Katalog hat
  seinen eigenen Verlauf.

## 10. Entscheidungen

1. **Auch einzelne Bilder:** ja, jede Aktion der Tabelle in Abschnitt 1, auch für ein
   einzelnes Bild (Bewerten per Taste in der Lightbox).
2. **Aufbewahrung:** 30 Tage und 200 Einträge.
3. **SigLIP-Vektor beim Entfernen:** wird gesichert.
4. **Strg+Z:** nur für die Aktionen des eigenen Browserfensters.

## 11. Tests

- Je Aktion: aufzeichnen, zurücknehmen, Zustand gleich dem vorherigen; nicht geänderte
  Bilder ohne Eintrag.
- Konflikt: Bewertung danach von Hand geändert → Bild übersprungen, Änderung bleibt.
- Tags: zwischendurch gelöschter Tag wird über den Pfad wieder angelegt; schon vorher
  vorhandene Zuordnungen bleiben beim Zurücknehmen von „vergeben“ stehen.
- Entfernen: gleiche id, Tags mit Quelle, Prompt-Verknüpfung, Variantengruppe,
  SigLIP-Vektor, Serie (vorhanden / inzwischen aufgelöst), `catalog_removed_files` und
  `catalog_removed` gelöscht; Pfad inzwischen neu importiert → übersprungen.
- Doppeltes Zurücknehmen → 409; verfallener Eintrag → 404; Wartung räumt nach Frist und
  Anzahl auf; `yamm-reset` leert die Tabellen.
- Fehler mitten in einer Aktion → weder Änderung noch Eintrag.
- Browser-Test: Metadaten einfügen, „↶ Rückgängig“ im Hinweis, Kachel zeigt wieder den
  alten Stand; Strg+Z ohne eigene Aktion; Verlauf zeigt den Eintrag als zurückgenommen.
