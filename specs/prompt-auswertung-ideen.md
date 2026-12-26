# Prompt-Auswertung: Ideen für später

**Zurückgestellt (2026-12-26):** erst wieder aufgreifen, wenn danach gefragt wird.

Ideensammlung vom 2026-12-19, aus dem Notizbuch ausgegliedert am 2026-12-26. Noch nichts
davon ist beschlossen; jede Idee braucht vor der Umsetzung eine eigene, genauere Spec bzw.
einen Abschnitt in `specs/prompt-auswertung.md`. Es gilt dasselbe wie für die bestehende
Auswertung: nur in Katalogtypen mit Prompts („KI-Bilder“, „Gemischt“), nur lesend, jeder
Eintrag führt zu seinen Bildern.

Grundlage, die es schon gibt:

- `prompts`: `core`, `negative`, `effective`/`effective_hash`, `model`, `sampler`,
  `steps`, `cfg_scale`, `generated_at`; Bilder über `prompt_images`.
- Phrasen (`insights.prompt_phrases`): LoRAs als `lora:<name>`, Gewichte werden verworfen.
- Familien (`families.py`, `family_queries.py`): Referenz und Wortänderungen je Text.
- Alternativen je Variantengruppe mit Bewertungen (`/api/search/prompt-variants`).
- SigLIP-Vektoren der Bilder, der Prompt-Texte und der Phrasen; Geschmacksprofil
  (`taste.py`).

„Gut“ und „abgelehnt“ wie in der Auswertung: gut ab 4 Sternen und nicht abgelehnt.

## 1. Statistik der bestehenden Auswertung

### 1.1 Phrasen statistisch absichern

Bei vielen Phrasen kommen einige mit Faktor ≥ 1,5 allein durch Zufall heraus.

- Je Phrase eine 2×2-Tafel (mit/ohne Phrase × gut/abgelehnt), exakter Fisher-Test, über
  alle geprüften Phrasen Benjamini-Hochberg-Korrektur (q-Wert).
- Mindestens eine Anzeige der Unsicherheit (q-Wert oder Vertrauensbereich des Faktors);
  offen, ob nicht gesicherte Phrasen ausgeblendet oder nur blass gezeigt werden.
- Rein in Python möglich (hypergeometrische Verteilung), keine neue Abhängigkeit nötig.
- Kleinster Aufwand; macht die vorhandene Auswertung belastbarer. **Empfohlen als
  Erstes.**

### 1.2 Prompt-Rangliste

Welche Prompts lohnen weitere Läufe?

- Je Prompt-Text (`effective_hash`) bzw. je Familie: Bilder, gute, abgelehnte.
- Sortiert nach der unteren Wilson-Grenze des Anteils guter Bilder, damit 1 von 1 nicht
  vor 18 von 20 steht; die abgelehnten als zweite Spalte (oder eigene Sortierung).
- Ort: Prompts-Tab, als Abschnitt der Auswertung oder als Sortierung der Liste
  „Liste | Familien“.

## 2. Gezieltere Vergleiche

### 2.1 Familien × Bewertung

Innerhalb einer Familie ist eine Wortänderung ein sauberer Vergleich, weil der Rest des
Prompts gleich bleibt (vgl. `specs/prompt-familien.md`, Abschnitt 5).

- Je Wortänderung („+ `rim lighting`“, „`red` → `blue`“) über alle Familien: mittlere
  Sterne der Texte mit und ohne, Differenz („⌀ +0,6 Sterne“), Zahl der Familien und Bilder.
- Sauberer als die Phrasen-Auswertung; lohnt erst mit genug bewerteten Bildern je Familie.
- Absicherung wie 1.1 (oder gepaarter Vergleich je Familie).

### 2.2 Phrase × Modell

Eine Phrase kann je Modell in entgegengesetzte Richtung neigen (SDXL ↔ Flux).

- Modell-Filter für die Phrasen-Auswertung (wie der Generator-Filter `prompt_model`).
- Oder eine Markierung, wenn eine Phrase in einem Modell zu gut, im anderen zu abgelehnt
  neigt.

### 2.3 Negativ-Prompt auswerten

`specs/prompt-auswertung.md` nimmt bisher nur den positiven Teil.

- Phrasen von `negative` getrennt gegen gute und abgelehnte Bilder, gleiche Regeln wie
  die Phrasen (Mindestzahlen, Faktor, ggf. 1.1).
- Eigener Abschnitt bzw. Umschalter „Prompt | Negativ“, damit sich die Listen nicht
  mischen.

### 2.4 LoRA-Gewichte und Sweet Spots

- Gewichte nicht mehr wegwerfen: aus `<lora:name:0.8>` Name und Gewicht lesen.
- Je LoRA: Bilder und Anteil gut/abgelehnt je Gewicht (gerundet auf 0,1 oder in
  Bereichen), das beste Gewicht hervorgehoben.
- Dazu Steps × CFG je Modell als kleine Heatmap (Anteil guter Bilder je Zelle, Zellen mit
  wenigen Bildern blass) statt der zwei getrennten Tabellen.

### 2.5 Entwicklung über die Zeit

- Mittlere Bewertung und Ablehnungsquote je Erzeugungsmonat (`generated_at`, sonst das
  Aufnahme- bzw. Importdatum des Bildes; offen, welches).
- Zeigt, ob die Prompts besser werden und ab welcher Modellversion sich etwas änderte;
  optional je Modell eine Linie.

## 3. Ableitungen (Vorschläge, nie automatisch angewandt)

### 3.1 Bereinigte Vorlage exportieren

- Aus den Bewertungen je Alternative (`/api/search/prompt-variants`) eine neue
  `{a|b}`-Vorlage nur mit den guten Alternativen (Schwelle offen, ggf. Wilson wie 1.2).
- Ausgabe als Text zum Kopieren oder als Wildcard-Datei für ComfyUI/A1111; nur lesend,
  das Sidecar bleibt unverändert.

### 3.2 Prompt für Bilder ohne Prompt

- Aus den SigLIP-Nachbarn mit Prompt die häufigsten Phrasen; optional fasst der
  Captioner sie zu einem Prompt (nur wo `Feature.CAPTIONER` gilt).
- Ergebnis als Vorschlag in `prompt_suggestions`, nie im Sidecar.

### 3.3 Prognose für einen neuen Prompt (experimentell)

- Den Text-Vektor eines eingefügten Prompts ins Geschmacksprofil (`taste.py`) geben.
- Zwischen Text- und Bildvektoren liegt eine Modalitätslücke, daher nur als Rang
  („wie die besten 20 % deiner Prompts“), nicht als Sterne.
- Vorher an bekannten Prompts messen (Rangkorrelation Prognose ↔ tatsächlicher Anteil
  guter Bilder), ob es trägt; sonst verwerfen.

## 4. Vorgeschlagene Reihenfolge

1. 1.1 Phrasen absichern (klein, verbessert Vorhandenes; 1.2 und 2.x nutzen es mit).
2. 2.1 Familien × Bewertung.
3. 1.2 Prompt-Rangliste.
4. Danach nach Bedarf: 2.3, 2.2, 2.4, 2.5, 3.1; 3.2 und 3.3 zuletzt.
