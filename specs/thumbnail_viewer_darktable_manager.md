Du bist ein erfahrener Software-Architekt und Entwickler. Entwickle die Kernlogik und das Datenmodell für eine lightweight Bildverwaltung namens **"thumbnail_viewer"** (ein reiner Viewer/Manager ohne Bildbearbeitung, analog zu Lightroom/Darktable).
Berücksichtige dabei unbedingt die vorhandene CLAUDE.md

Das Tool greift ausschließlich **lesend** auf die bestehende SQLite-Datenbank von Darktable zu (`%LOCALAPPDATA%\darktable\library.db` und `data.db`). Für lokale Tests nutze die SQLite-Dateien im Projektordner `./darktable/`.

---

### 1. Darktable-Datenimport & Analyse
Lies und verarbeite lesend die folgenden Haupt-Metadaten aus den Darktable-Datenbanken:
- **Pfade & Dateinamen** (aus `images` / `film_rolls`)
- **Dimensions & Zeitstempel** (Breite, Höhe, Exif-Datum)
- **Ratings / Sterne** (0-5 Sterne)
- **Thumbnails** (falls in DB gecacht oder direkt aus dem lokalen Darktable-Cache/Pfad)
- **Tag-Hierarchien**: Darktable verwaltet Tags (inkl. verschachtelter Unter-Tags wie `bikini|black` oder `bikini|red`) in der `data.db` (siehe `tags` und `tagged_images`).

---

### 2. Datenmodell & Schema-Design (Anwendungs-DB oder In-Memory Cache)
Definiere ein optimales Schema/Tabellenlayout für `thumbnail_viewer`:
- **Tags-Handling**:
  - Trenne hierarchische Tags sauber auf (z.B. Parent-Child-Beziehung oder M:N-Zuordnungstabelle `image_tags`).
  - Ein Bild muss mehreren Tags gleichzeitig zugeordnet werden können.
  - Verwende Datenbank-Indizes für Schlagwörter und Tags, um schnelle Filtermöglichkeiten und Multi-Tag-Suchen zu garantieren (z. B. kombinierte Suche nach `Beach` UND `Caribbean`).

---

### 3. Aufgabenstellung & Deliverables
Erstelle:
1. **Datenbank-Analyse / SQL-Queries**: SQL-Queries zum Auslesen aller erforderlichen Metadaten inkl. hierarchischer Tags aus den Darktable-Dateien (`library.db` / `data.db`).
2. **Schema-Entwurf**: Ein performantes Datenmodell für den `thumbnail_viewer`, das schnelle Tag-Abfragen und Multi-Tag-Filtering unterstützt.
3. **Anwendungsarchitektur**: Einen sauberen Read-Only-Data-Access-Layer (in Python, Node.js oder Rust – wähle die am besten passende Sprache für CLI/Viewer-Tools), der die Daten einliest und für das UI aufbereitet.

**Wichtig:** 
- Schreibe **niemals** in die originale Darktable-Datenbank.
- Achte auf performante Indizierung für Tag-Suchen.