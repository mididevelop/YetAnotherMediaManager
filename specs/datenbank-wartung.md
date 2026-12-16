# Vorschlag: Datenbank-Wartung und Reorganisation

Stand 2026-11-15 (YAMM 0.43.0, PostgreSQL 18.6, pgvector 0.8.7). Die Zahlen stammen aus dem
laufenden Container (`yamm-postgres`), nur lesend abgefragt.

## 1. Ausgangslage

| Datenbank | Größe | Bemerkung |
|---|---|---|
| größter Katalog | 1201 MB | ~53 500 Bilder, Hauptlast |
| zwei mittlere Kataloge | je 105–115 MB | einer davon der Standardkatalog `yamm` |
| zwei kleine Kataloge | je 23–31 MB | darunter `yamm_test_cat` (Katalog „Test“, wird mitgesichert) |
| 10 × `yamm_*_test`, `yamm_*e2e` | je 9–11 MB | Reste von Testläufen (keine Kataloge) |

Verteilung im größten Katalog:

| Objekt | Größe |
|---|---|
| `image_embeddings` (CNN, `Vector(1024)`) | 718 MB, davon HNSW-Index 406 MB |
| `image_clip_embeddings` (SigLIP, `Vector(768)`) | 424 MB, davon HNSW-Index 203 MB |
| `catalog_images` | 48 MB |
| alles andere | < 3 MB |

**→ Über 95 % der Datenbank sind Vektoren und ihre HNSW-Indizes.** Wartung und Reorganisation
lohnen sich vor allem dort; die eigentlichen Katalogtabellen sind klein.

Heute gibt es: Backups mit Prüfung (`yamm-backup`, `--verify`), `yamm-catalog-check`
(Dateien/Thumbnails), `yamm-catalog-audit` (Konsistenz, nur lesend), das Löschen fertiger Jobs
beim Start. Es gibt **keine** Datenbankwartung im engeren Sinn (kein `ANALYZE`/`VACUUM`/`REINDEX`
irgendwo im Code, keine Server-Konfiguration außer `random_page_cost` und `jit`).

## 2. Befunde

### B1 – Verwaiste CNN-Embeddings (Datenfehler, klein)
1021 Zeilen in `image_embeddings` gehören zu keinem Katalogbild – alle zu Bildern, die *aus dem
Katalog entfernt* wurden (`catalog_removed_files`). Ursache: `image_embeddings` hängt über
`file_path` (Text) statt über einen Fremdschlüssel am Bild. Beim *Löschen* räumt `removal.py`
auf, beim *Entfernen* nicht. `image_clip_embeddings` hat das Problem nicht
(`image_id … ON DELETE CASCADE`).

### B2 – Serverstatistik verloren
`pg_stat_user_tables` zeigt für Tabellen mit 53 000 Zeilen `n_live_tup = 0`, `idx_scan = 0`,
kein `last_autoanalyze`. Die kumulative Statistik geht bei einem nicht sauberen Herunterfahren
verloren (WSL/Docker beendet, Crash-Recovery). Folge: Autovacuum/Autoanalyze laufen erst wieder,
wenn genug *neue* Änderungen gezählt wurden; nach Import, Restore oder Reset arbeitet der
Planer mit veralteten Schätzungen.

### B3 – Speicher-Einstellungen sind Docker-Standard
`shared_buffers = 128MB`, `maintenance_work_mem = 64MB`, `/dev/shm` des Containers 64 MB.
Ein HNSW-Index von 406 MB passt beim Aufbau nicht in 64 MB → pgvector baut dann sehr langsam
(Hinweis „hnsw graph no longer fits into maintenance_work_mem“). Das trifft jeden Restore,
`yamm-reset`, `copy_embeddings` und jedes `REINDEX`. Parallele Index-Builds brauchen zudem
`/dev/shm` – 64 MB reichen dafür nicht.

### B4 – HNSW-Indizes altern
Gelöschte Vektoren werden von `VACUUM` aus dem Graphen entfernt, die Graphqualität (Recall)
sinkt aber nach vielen Löschungen/Neuanalysen. Ein periodischer oder anlassbezogener
Neuaufbau fehlt.

### B5 – Vektoren in voller Genauigkeit
CNN 1024 × float32 = 4 KB pro Bild, SigLIP 768 × float32 = 3 KB. Für Ähnlichkeitssuche mit
Kosinus-Schwellen ist `halfvec` (float16) praktisch gleichwertig und halbiert Tabelle *und*
Index (~1,1 GB → ~0,55 GB im größten Katalog).

### B6 – Test-Datenbanken bleiben liegen
Zehn `yamm_*_test`/`*_e2e`-Datenbanken (~100 MB) liegen auf dem Produktionsserver. Sie sind
durch `RESERVED_SUFFIXES` keine Kataloge (werden also nicht gesichert), aber Ballast.

### B7 – Kleinkram
- `catalog_removed_files` wächst unbegrenzt (heute 1054 Zeilen; Einträge zu Dateien, die es
  nicht mehr gibt, sind nutzlos). ✅ 2026-11-23: Wartung und `yamm-db prune` vergessen nach
  der Frist Einträge, deren Datei endgültig weg ist (`gone_files`; ein nur unerreichbarer
  Ordner behält sie).
- 16 von 37 Tags ohne Zuordnung (nur melden, nicht automatisch löschen – Tags können bewusst
  vorbereitet sein).

## 3. Vorschlag

### 3.1 Sofortmaßnahmen (ohne Code, einmalig) – erledigt 2026-11-15

1. Backup aller Kataloge (`yamm-backup`), dann:
2. `VACUUM (ANALYZE)` in jeder Katalogdatenbank.
3. Verwaiste CNN-Embeddings löschen (B1) – **nur die entfernter Bilder**:
   ```sql
   DELETE FROM image_embeddings e
   WHERE NOT EXISTS (SELECT 1 FROM catalog_images c
                     WHERE c.path = e.file_path OR c.original_path = e.file_path)
     AND (EXISTS (SELECT 1 FROM catalog_removed r WHERE r.path = e.file_path)
          OR EXISTS (SELECT 1 FROM catalog_removed_files r WHERE r.path = e.file_path));
   ```
   *Achtung:* `yamm-reset` behält die CNN-Embeddings absichtlich (sie gehören zu den Dateien,
   ein erneuter Import spart Stunden). Ein leerer, zurückgesetzter Katalog hat deshalb nur
   „verwaiste“ Embeddings, die erhalten bleiben müssen. Am 2026-11-15 wurden die 7169 von
   `yamm` versehentlich mitgelöscht und aus dem Backup zurückgeholt; gelöscht blieben 1021
   (größter Katalog) und 20 (ein kleiner Katalog), alle zu entfernten Bildern. Dieselbe Regel
   gilt für `yamm-db prune` (3.3) und für R1.
4. Test-Datenbanken droppen (B6) – Liste vorher prüfen, `yamm_test_cat` ist ein echter Katalog
   und bleibt.

### 3.2 PostgreSQL-Konfiguration (docker-compose, B3)

```yaml
postgres:
  shm_size: 2g                         # > maintenance_work_mem: paralleler HNSW-Aufbau legt den Graphen in /dev/shm
  command: [
    "postgres",
    "-c", "random_page_cost=1.1",
    "-c", "jit=off",
    "-c", "shared_buffers=1GB",        # HNSW-Indizes (~600 MB) bleiben im Cache
    "-c", "effective_cache_size=4GB",
    "-c", "maintenance_work_mem=1GB",  # HNSW-Build passt in den Speicher
    "-c", "max_parallel_maintenance_workers=2",
    "-c", "autovacuum_naptime=5min",   # Desktop-Last, keine Dauerlast
  ]
```

Werte an den RAM des WSL anpassen (Richtwert: `shared_buffers` ≈ ¼ des dem WSL zugewiesenen
RAMs). Zusätzlich `stop_grace_period: 60s`, damit Docker PostgreSQL sauber herunterfahren lässt
(mildert B2).

### 3.3 Neues Werkzeug `yamm-db` (Wartung, je Katalog oder `--all`)

| Unterbefehl | Wirkung | Sperren |
|---|---|---|
| `status` | Größe je Tabelle/Index, tote Zeilen, letztes (Auto-)Analyze/Vacuum, verwaiste Zeilen, Einstellungs-Check (B3), ungenutzte Indizes – nur lesend | keine |
| `analyze` | `ANALYZE` aller Tabellen | keine |
| `vacuum` | `VACUUM (ANALYZE)` | keine |
| `prune` | verwaiste CNN-Embeddings, `upscale_results` ohne Ergebnisdatei im Katalog, fertige Jobs älter als N Tage, `catalog_removed_files` ohne Datei; `--dry-run` zeigt nur | kurz, je Tabelle |
| `reindex` | `REINDEX INDEX CONCURRENTLY` der HNSW-Indizes mit `SET maintenance_work_mem` für die Sitzung | online |
| `compact` | `VACUUM FULL` einzelner Tabellen nach großen Löschungen | **exklusiv** – nur mit gestopptem Viewer (Instanz-Sperre aus `shared/instance.py` nutzen) |

Regeln:
- Jeder schreibende Unterbefehl außer `analyze`/`vacuum` setzt ein Backup voraus, das jünger als
  24 h ist (sonst eins anlegen oder mit `--no-backup` ausdrücklich verzichten) – wie `yamm-reset`.
- Gleiche Logik als Service-Modul (`yamm/shared/db_maintenance.py`), CLI und API sind dünne Hüllen
  (CLAUDE.md §3: Endpunkte entkoppelt).

### 3.4 Automatik im Thumbnail-Viewer

1. **`ANALYZE` nach Massenänderungen** (behebt B2 praktisch): am Ende von Ordner-Import,
   Darktable-Import, `yamm-analyse`/CLIP-Analyse, Restore, Reset, `copy_embeddings`, Relocate.
   Nur die betroffenen Tabellen, dauert Sekunden.
2. **Geplante Wartung** (umgesetzt 2026-11-16, je Katalog planbar: `catalog_info.maintenance_days`
   / `maintenance_hour`, Planer im Server prüft *alle* Kataloge, Queue „Wartung“; Schritte
   bisher: verwaiste CNN-Embeddings entfernter Bilder löschen, `VACUUM (ANALYZE)` je Tabelle;
   `reindex` folgt mit Schritt 7). Ursprünglicher Vorschlag: als Job auf eigener Queue, Standard wöchentlich nachts, *nach* dem
   geplanten Backup: `prune` → `vacuum` → bei Bedarf `reindex` (Kriterium: seit dem letzten
   Neuaufbau > 20 % der Vektoren gelöscht oder ersetzt; Zähler in `catalog_info` speichern, nicht
   in der verlierbaren Serverstatistik). Abbrechbar wie die anderen Jobs.
   Konfiguration: `<Maintenance> Enabled`, `IntervalDays`, `JobRetentionDays`, `ReindexThreshold`.
3. **Statusseite (⚙ → Status)**: Abschnitt „Datenbank-Wartung“ mit Größe je Katalog, letzter
   Wartung, verwaisten Zeilen, Warnung bei Standard-Speichereinstellungen; Knopf „Jetzt warten“.
   `/api/status` liefert dieselben Werte.
4. `yamm-catalog-audit` meldet zusätzlich verwaiste Embeddings und ungenutzte Tags (bleibt
   nur lesend).

### 3.5 Reorganisation des Schemas (Alembic-Migrationen)

**R1 – `image_embeddings` an das Katalogbild binden (behebt B1 dauerhaft).**
*Entschieden 2026-11-22: nicht umgesetzt.* Ein Fremdschlüssel mit `ON DELETE CASCADE`
widerspricht zwei gewollten Funktionen: `yamm-reset` behält die CNN-Embeddings, und ein
neuer Katalog kopiert die Embeddings eines anderen, bevor er Bilder hat. Stattdessen bleiben
die Embeddings am Dateipfad; die Wartung löscht die entfernter Bilder nach einer Frist
(`<Maintenance> PruneAfterDays`, 30 Tage), Embeddings nie katalogisierter Dateien nie.
Ursprünglicher Vorschlag:
Neue Spalte `image_id` (`ForeignKey catalog_images.id ON DELETE CASCADE`) plus `role`
(`current` | `original`), weil heute auch Embeddings der hochskalierten Originale über
`original_path` existieren. Migration: über `path`/`original_path` zuordnen, Unzugeordnetes
löschen, `file_path` entfernen. Danach entfallen das manuelle Aufräumen in `removal.py`,
`upscaled.py` und das Umschreiben in `relocate.py`.
*Abwägung:* Entfernte und später wieder importierte Bilder werden neu analysiert – das ist
korrekt und kostet nur Rechenzeit im Hintergrundjob.

**R2 – `halfvec` für beide Vektortabellen (B5).**
Spalten auf `halfvec(1024)` / `halfvec(768)`, Indizes mit `halfvec_cosine_ops` neu aufbauen.
Vorher prüfen: Duplikat-Treffer und semantische Suche auf einem Testkatalog mit beiden Varianten
vergleichen (Schwellenwerte in `<Duplicates>` evtl. minimal anpassen). Der Migrationsschritt
baut die Indizes neu – braucht 3.2, sonst dauert er sehr lange.

**R3 – HNSW-Parameter explizit setzen.**
`m = 16, ef_construction = 64` ausdrücklich in Modell und Migration festhalten (heute pgvector-
Standard implizit), damit `reindex` reproduzierbar ist und Änderungen später bewusst erfolgen.

**R4 – Autovacuum je Tabelle.**
Für `image_embeddings`, `image_clip_embeddings`, `catalog_images`, `jobs`:
`autovacuum_vacuum_scale_factor = 0.05`, `autovacuum_analyze_scale_factor = 0.02` (statt 0.2/0.1)
per `ALTER TABLE … SET (…)` in einer Migration – gilt dann für alle bestehenden und neuen Kataloge.

**R5 – Test-Datenbanken.**
Test-Fixtures räumen ihre Datenbanken im `finally` ab (einige tun es schon); ein Session-Fixture
in `tests/conftest.py` droppt am Ende alle `yamm_*_test`/`*_e2e`, die der Lauf angelegt hat.
✅ 2026-11-23: `_drop_test_databases` (Vergleich vorher/nachher, `YAMM_KEEP_TEST_DATABASES=1`
behält sie); die liegengebliebenen Datenbanken sind gelöscht.

## 4. Reihenfolge und Aufwand

| Schritt | Inhalt | Aufwand | Risiko | Stand |
|---|---|---|---|---|
| 1 | Sofortmaßnahmen 3.1 | 15 min | gering (Backup vorher) | ✅ 2026-11-15 |
| 2 | Postgres-Konfiguration 3.2 | klein | gering, Neustart des Containers | ✅ Compose angepasst, aktiv seit dem Container-Neustart (geprüft 2026-11-23) |
| 3 | `ANALYZE` nach Massenänderungen 3.4.1, R4 | klein | gering | ✅ 2026-11-15 |
| 4 | `yamm-db` mit `status`/`analyze`/`vacuum`/`prune` | mittel | gering | ✅ 2026-11-22, dazu `maintain`; verlorene Statistik wird erkannt und beim Serverstart per `ANALYZE` wiederhergestellt (B2) |
| 5 | R1 (FK für CNN-Embeddings) | mittel | mittel – Migration mit Datenumbau | ✅ 2026-11-22 als Frist statt FK (siehe R1) |
| 6 | geplante Wartung + Statusseite 3.4.2/3 | mittel | gering | ✅ 2026-11-16 je Katalog planbar (ohne `reindex`); Größenanzeige (je Katalog, Tabellen des aktiven) 2026-11-24 |
| 7 | `reindex`/`compact`, R3 | klein | gering | ✅ 2026-11-22: Zähler per Trigger in `vector_index_churn` statt `catalog_info` (je Tabelle, übersteht Absturz und Reset), Neuaufbau in der geplanten Wartung ab 20 %; `compact` mit Instanz-Sperre; `reindex` ohne Backup-Pflicht (ändert keine Daten) |
| 8 | R2 (`halfvec`) nach Vergleichstest | mittel | mittel – Suchergebnisse ändern sich minimal | ✅ 2026-12-11 (Migration `halfvec`, Vergleich im Notizbuch), dazu `hnsw.ef_search` ≥ 200 für alle Vektorsuchen |

Schritte 1–3 bringen den größten Nutzen für wenig Aufwand; 5 und 8 sind die eigentliche
Reorganisation und sollten je ein eigenes Release bekommen (Backup-Kompatibilität:
`yamm-restore` migriert ältere Dumps über Alembic, die Migrationen müssen also auch auf
wiederhergestellten Alt-Daten laufen).

## 5. Offene Fragen

- ~~Sollen Embeddings entfernter Bilder bewusst erhalten bleiben (schnellere Wiederaufnahme)? Dann
  statt R1 nur `prune` mit Frist (z. B. 30 Tage nach Entfernen).~~ Ja, Frist 30 Tage
  (entschieden 2026-11-22).
- ~~Wie viel RAM hat das WSL? Davon hängen die Werte in 3.2 ab.~~ Rund 15 GB; die Werte
  aus 3.2 (1 GB / 4 GB / 1 GB) passen (geprüft 2026-11-23).
- ~~Wartung über alle Kataloge in einem Job oder je Katalog einzeln planbar?~~ Je Katalog
  (entschieden 2026-11-16).
