# Ordner je Katalog ausblenden

Stand 2026-11-24 (YAMM 0.52.0). Aus dem Notizbuch, Punkt 5: „für den jeweiligen Katalog in
der Ordner Ansicht soll es möglich sein, andere Verzeichnisse auszublenden“.

## 1. Ausgangslage

- Der Ordnerbaum der Ordneransicht (`DirectoryPicker`, `@yamm/ui`) zeigt in **jedem**
  Katalog alle Medienwurzeln aus `<Media> Root` (z. B. `~/test`, `/mnt/d/media`,
  `/mnt/d/bilder`, `/mnt/e/archiv`) und darunter jeden Ordner, dessen Name nicht mit `.`
  beginnt (`/api/dirs`).
- Die Wurzeln gelten für den Server, nicht je Katalog. Ein Katalog „Arbeit“ sieht so
  auch die privaten Ordner, und umgekehrt.
- Derselbe Baum ist die Zielauswahl im Dialog „Verschieben“.

## 2. Ziel

Jeder Katalog hat eine eigene Liste **ausgeblendeter Ordner**. Ausgeblendete Ordner und
alles darunter erscheinen in diesem Katalog nicht im Ordnerbaum. Andere Kataloge sind nicht
betroffen.

**Ausblenden ist nur Anzeige, keine Sperre.** Der Zugriff über `/api/dirs`, `/api/images`,
Thumbnails, Verschieben, Aufteilen, Ordnerüberwachung, Hotfolder, Import, Prüfung
(`yamm-catalog-audit`) bleibt unverändert. Sonst würden Katalogbilder in einem
ausgeblendeten Ordner plötzlich unerreichbar.

## 3. Datenmodell

`catalog_info.hidden_dirs text[] NOT NULL DEFAULT '{}'` (Migration). Gespeichert werden
absolute Pfade, so wie der Baum sie zeigt (aufgelöst, ohne `/` am Ende), sortiert, ohne
Doppelte. Ein Eintrag gilt für den Ordner selbst und alles darunter (ganze Pfadteile:
`/a/b` blendet `/a/b/c` aus, nicht `/a/bc`).

- `CatalogManager.update(hidden_dirs=…)` prüft und normalisiert: absolut, nicht `/`,
  höchstens 1000 Einträge; sonst `CatalogError` (HTTP 422).
- Ein Katalog ohne die Migration liest die Liste als leer (`_OPTIONS`, wie die übrigen
  Optionen).
- Einträge zu Ordnern, die es nicht mehr gibt, schaden nicht. Der Katalog-Dialog zeigt sie
  und man kann sie dort entfernen.

## 4. Pfade folgen beim Verschieben

`relocate()` (gemeinsamer Weg von `yamm-relocate`, Verschieben/Umbenennen in der
Ordneransicht und „Ordner aufteilen“) verschiebt auch die Einträge in `hidden_dirs`, die
unter dem alten Pfad liegen, in derselben Transaktion. Es gilt dieselbe Regel wie für die
Katalogpfade: Betroffen ist nur der Katalog, in dem verschoben wird.

## 5. API

- `GET /api/catalogs`: Jeder Katalog liefert `hidden_dirs: string[]`.
- `PATCH /api/catalogs/{database}` mit `{"hidden_dirs": [...]}` ersetzt die ganze Liste.
- `/api/dirs` bleibt unverändert und generisch (gemeinsamer Media-Router).

Gefiltert wird im Client. Der Baum kennt die Liste aus dem Katalogzustand, der nach jedem
`PATCH` und beim Fokus des Fensters frisch geladen wird. So gibt es auf dem Server keinen
Cache, der nach einem Verschieben veraltet.

## 6. Oberfläche

**Ordnerbaum (Ordneransicht und Zielauswahl beim Verschieben)**

- Ausgeblendete Ordner fehlen samt Unterordnern.
- Fährt man mit der Maus über einen Ordner, erscheint der Knopf „Ausblenden“ (Auge). Bei
  einem ausgeblendeten Ordner heißt er „Einblenden“. Das geht auch für Wurzeln, und es geht
  nur in der Ordneransicht. In der Zielauswahl beim Verschieben ändert man die Liste nicht.
- Im Kopf des Baums steht der Schalter „Ausgeblendete (n)“, sobald es Einträge gibt. Ist er
  an, zeigt der Baum alles, ausgeblendete Ordner abgeschwächt mit „Einblenden“.
- Liegt der gewählte Ordner in einem ausgeblendeten Zweig (z. B. über „Ordner öffnen“ aus
  dem Katalog oder weil er gerade ausgeblendet wurde), bleibt der Weg zu ihm abgeschwächt
  sichtbar. Der übrige ausgeblendete Inhalt bleibt verborgen.

**Ordneransicht (rechts)**: Ist der gezeigte Ordner ausgeblendet, erscheint der Hinweis
„In diesem Katalog ausgeblendet (über …)“ mit dem Knopf „Einblenden“. Der entfernt den
Eintrag, der den Ordner verdeckt.

**Katalog-Dialog**: Unter jedem Katalog steht die Zeile „Ausgeblendete Ordner“ mit den
Einträgen. Jeder Eintrag lässt sich mit × einzeln entfernen. Ohne Einträge erscheint die
Zeile nicht.

## 7. Nicht Teil davon

- Kein Ausblenden in der Katalogansicht (Ordnerfilter der Seitenleiste, `FolderTree`): Dort
  stehen nur Ordner mit Katalogbildern.
- Keine Muster (Glob/Regex), nur ganze Pfade.
- `has_children` eines Ordners, dessen Unterordner alle ausgeblendet sind, bleibt wahr. Das
  Aufklappen zeigt dann eine leere Liste. Das wird bewusst hingenommen, weil sonst `/api/dirs`
  die Liste kennen müsste.

## 8. Tests

- `CatalogManager.update`: Normalisieren (Schrägstrich am Ende, Doppelte, Sortierung),
  Ablehnen relativer Pfade und von `/`, Liste leeren.
- `relocate`: Ein Eintrag unter dem alten Pfad zieht mit, ein Nachbar mit gleichem Präfix
  (`old2`) nicht.
- API: `PATCH` mit `hidden_dirs` liefert die normalisierte Liste in `GET /api/catalogs`.
