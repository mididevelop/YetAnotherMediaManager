# Varianten: Bilder, die keine Duplikate voneinander sind

Stand 2026-12-06 (nach YAMM 0.65.2). Wunsch: „Ich muss einzelne Ordner oder auch Dateien
markieren können, damit sie nicht von der Duplikat-Suche berücksichtigt werden. Oft sind es
Winzigkeiten, die aber zu einer Serie gehören.“

## 1. Ausgangslage

- Die Duplikat-Suche (Tab „Duplikate“, Vergleich nach Bildinhalt) meldet Bilder, deren
  CNN-Vektoren sich ähnlicher sind als die eingestellte Schwelle. Varianten eines Motivs
  (ein anderer Seed, ein kleiner Unterschied, eine Belichtungsreihe) landen so in einer
  Gruppe, obwohl beide Bilder bleiben sollen.
- Bilder einer Serie stören schon heute nicht, solange der Filter Serien stapelt
  (Standard): Die Suche vergleicht von jeder Serie nur ein Bild. Nicht jede Gruppe von
  Varianten ist aber eine Serie, und mit „Serien einzeln“ melden sie sich wieder.

## 2. Ziel

Bilder lassen sich als **Varianten voneinander** markieren. Die Duplikat-Suche meldet ein
Paar von Varianten nicht mehr. **Ein Bild bleibt in der Suche:** Eine echte Kopie in einem
anderen Ordner oder ein Bild außerhalb der Markierung wird weiter gefunden. Markiert wird
auf zwei Arten:

1. **Ordner** (je Katalog): Alle Bilder in einem markierten Ordner und darunter sind
   Varianten voneinander. Das gilt auch für Bilder, die später dazukommen.
2. **Bildgruppen**: Eine Auswahl von Bildern wird zu einer Variantengruppe. Die Bilder
   einer Gruppe sind Varianten voneinander.

Zwei Bilder sind Varianten, wenn beide unter demselben markierten Ordner liegen oder
beide in derselben Variantengruppe sind. Bei verschachtelten Einträgen (`/a` und `/a/b`)
zählt der äußere: `/a/b/x` und `/a/c/y` sind Varianten.

Wirkt nur auf den Vergleich nach **Bildinhalt**. Der Vergleich nach Dateiname, „≈ Ähnliche“
und die semantische Suche bleiben unverändert: Sie suchen, sie melden keine Duplikate.
Die Analyse (Vektoren) läuft für markierte Bilder weiter.

## 3. Datenmodell (Migration)

- `catalog_info.variant_dirs text[] NOT NULL DEFAULT '{}'`: absolute Ordner wie bei
  `hidden_dirs` (aufgelöst, ohne `/` am Ende, sortiert, ohne Doppelte, höchstens 1000,
  geprüft von `normalise_dirs`). Ein Katalog ohne die Migration liest die Liste als leer.
- Tabelle `catalog_variants (image_id PK → catalog_images ON DELETE CASCADE, group_id
  int NOT NULL)`, Index auf `group_id`, Gruppennummern aus der Sequenz
  `catalog_variant_group_seq`. Ein Bild gehört zu höchstens einer Gruppe.

Ein entferntes oder gelöschtes Bild verlässt seine Gruppe (Kaskade). Eine Gruppe mit nur
noch einem Bild schadet nicht und wird nicht eigens aufgeräumt.

## 4. Pfade folgen

`relocate()` (Verschieben, Umbenennen, Aufteilen, `yamm-relocate`) verschiebt Einträge in
`variant_dirs` wie die in `hidden_dirs`. „Ordner löschen“ streicht Einträge im gelöschten
Ordner und darunter. Die Variantengruppen hängen an den Bildern, nicht an Pfaden, und folgen
von selbst.

## 5. Ablauf im Scan

`scan_files()` liefert die Paare. Vor dem Bilden der Gruppen (Zusammenhangskomponenten)
streicht `drop_variants()` jedes Paar, dessen Bilder Varianten sind. Erst dann entstehen die
Gruppen: Zwei Varianten können trotzdem in einer Gruppe landen, wenn ein drittes Bild beiden
gleicht (z. B. eine Kopie außerhalb des Ordners). Das ist gewollt: Die Kopie ist ein Duplikat.

## 6. API

- `GET /api/catalogs`: Jeder Katalog liefert `variant_dirs: string[]`.
- `PATCH /api/catalogs/{database}` mit `{"variant_dirs": [...]}` ersetzt die Liste.
- `POST /api/duplicates/variants` mit `{"image_ids": [...]}` (mindestens 2): Die Bilder
  werden eine Gruppe. Gehören einige schon zu Gruppen, werden diese Gruppen
  zusammengelegt. Antwort: `{"group_id", "images"}` (Zahl der Bilder in der Gruppe).
- `POST /api/duplicates/variants/remove` mit `{"image_ids": [...]}`: Die Bilder verlassen
  ihre Gruppe. Antwort: `{"removed"}`.
- Katalogbilder (`/api/catalog/images…`) tragen `variant_group: {"id", "size"} | null`:
  die Variantengruppe des Bildes und die Zahl ihrer Bilder (Nachtrag 2026-12-07).

## 7. Oberfläche

- **Duplikate-Ergebnis**: Jede Gruppe hat den Knopf „≠ Keine Duplikate“. Er macht alle
  Bilder der Gruppe zu Varianten und nimmt die Gruppe aus dem Ergebnis. In der Leiste
  oben macht „≠ Markierte sind Varianten“ die markierten Bilder (mindestens 2) zu einer
  Gruppe. Gruppen, in denen danach kein Paar mehr übrig bleibt, verschwinden. Der nächste
  Scan rechnet genau.
- **Auswahlleiste des Katalogs**: „≠ Varianten“ (mindestens 2 Bilder) und „≠ aufheben“.
- **Ordneransicht** und **Menü „📁 Ordner ▾“** des Katalogs: „≠ Keine Duplikate
  untereinander“ nimmt den Ordner in `variant_dirs` auf, „≠ Varianten-Ordner aufheben“
  (Menü) bzw. „Aufheben“ am Abzeichen „≠ Varianten-Ordner (über …)“ der Ordneransicht
  entfernt den Eintrag, der den Ordner abdeckt.
- **Katalogdialog**, Reiter „Ordner“: der Abschnitt „Varianten-Ordner“ mit den Einträgen,
  jeder mit × entfernbar.
- **Kachel**: Ein Bild in einer Variantengruppe trägt oben rechts das Abzeichen „≠ n“
  (n = Bilder der Gruppe; Tooltip mit der Gruppennummer). Nach „≠ Varianten“ und
  „≠ aufheben“ lädt die Ansicht die betroffenen Kacheln neu. Bilder, die nur über einen
  Varianten-Ordner Varianten sind, tragen es nicht: Das zeigt die Ordneransicht.
  Ein Klick auf das Abzeichen zeigt genau diese Gruppe, auch abgelehnte und fehlende
  Bilder (`variant_group_id`, Chip „≠ Variantengruppe n“). Das ✕ am Chip stellt den Filter
  von vorher wieder her (Nachtrag 2026-12-14).
- **Filter „nur Varianten“** unter „Prompt ▾“, ohne Prompts unter „Datei ▾“ (`variants`): Bilder einer Variantengruppe
  und alle Bilder in Varianten-Ordnern (Nachtrag 2026-12-14). Er lässt sich mit den
  anderen Filtern verbinden und speichern, die Anzeige einer Gruppe nicht.

## 8. Nicht Teil davon

- Kein Abzeichen an der Kachel für Bilder in einem Varianten-Ordner (nur für Gruppen,
  siehe 7).
- Keine Liste aller Variantengruppen. Aufheben geht über die Auswahl; alle Varianten
  zusammen zeigt der Filter „nur Varianten“ (Abschnitt 7).
- Kein Einfluss auf den Vergleich nach Dateiname.

## 9. Tests

- `drop_variants`: Paar im selben markierten Ordner fällt weg, Paar über die Ordnergrenze
  bleibt, Nachbar mit gleichem Präfix (`/a/b2`) zählt nicht, verschachtelte Einträge,
  Gruppen.
- Gruppen: Anlegen, Zusammenlegen, Aufheben, weniger als zwei Bilder abgelehnt;
  `variant_groups_of_images` und `variant_group` der Katalogbilder.
- Scan über die API: Ein Paar meldet sich, nach dem Markieren nicht mehr.
- `CatalogManager.update(variant_dirs=…)`, `relocate` zieht `variant_dirs` mit,
  Ordner löschen streicht sie.
