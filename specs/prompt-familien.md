# Prompt-Familien

Stand 2026-12-18 (YAMM 0.103.0), umgesetzt (Abschnitte 2–4). Wunsch: Prompts, die sich nur in wenigen Stellen
unterscheiden, als Familie sehen: eine Vorlage und was jede Fassung daran ändert. Nur
lesend; nur in Katalogtypen mit Prompts. Braucht keine Inhaltssuche (reiner
Textvergleich, ohne numpy).

## 1. Probe (2026-12-18, `ki-test`, 93 Prompt-Texte)

- Vergleich über die Phrasen-Stücke der Abdeckung taugt nicht: Wechselt ein Wort, ändern
  sich die Stückgrenzen („leaning against a wrought-iron gate“ statt „leaning against“
  + Variante).
- Vergleich über Wortpaare (Jaccard ≥ 0,4): 13 Familien mit 36 Texten. Die Unterschiede
  je Fassung auf Wortebene (`difflib`) lesen sich gut:
  - 8 Texte einer Personen-Vorlage: „18 → late 20s“, „+ eastern european“,
    „athletic → small“, „wavy lob → sharp chin-length bob“.
  - Die Vorlage `{a vintage bicycle|a wrought-iron gate}` und ihre drei ausgeschriebenen
    Fassungen bilden eine Familie: „{…} → a wrought-iron gate“.
  - Zwei Texte, die sich nur in Groß-/Kleinschreibung oder Satzzeichen unterscheiden,
    erscheinen als Familie ohne Unterschied.

## 2. Verfahren (`prompt_manager/families.py`, ohne Datenbank)

- Wörter eines Prompts: Hauptteil (`core`, sonst alles), LoRAs und Gewichte entfernt;
  eine Variantengruppe `{a|b}` zählt als ein Wort. Verglichen wird klein geschrieben,
  angezeigt wie geschrieben.
- Ähnlichkeit zweier Texte: Jaccard ihrer Wortpaare (Bigramme). Ab
  `MIN_SIMILARITY` = 0,4 gehören sie zur selben Familie (Union-Find).
- Damit große Kataloge schnell bleiben, wird nicht jedes Paar verglichen: Jeder Text
  bekommt eine Signatur (One-Permutation-MinHash, 64 Fächer, in 32 Bändern zu je 2).
  Texte mit einem gleichen Band sind Kandidaten; je Band werden neue Texte nur mit bis
  zu 20 Vertretern genau verglichen. Bei wenigen Texten (bis 2000) werden alle Paare
  verglichen.
- Bezugsfassung einer Familie: der Text mit den meisten Bildern (bei Gleichstand der
  kürzere). Die anderen zeigen ihre Unterschiede dazu als Folge von Änderungen
  (alt → neu, nur hinzugefügt, nur entfernt).
- Nur Texte mit Bildern zählen. Eine Familie hat mindestens zwei Texte.

## 3. Oberfläche (Prompts-Tab)

- Umschalter „Liste | Familien“ über der Prompt-Liste.
- „Familien“: Karten, die mit den meisten Bildern zuerst. Kopf: Zahl der Prompts und
  Bilder, mittlere Sterne, abgelehnte; „Alle Bilder“ zeigt die Bilder der Familie im
  Katalog.
- Darin die Bezugsfassung (Text, Vorschaubilder, „Bilder zeigen“), darunter je Fassung
  eine Zeile: Vorschaubilder, die Änderungen als kleine Marken („18 → late 20s“,
  „+ slavic“, „− has“), Bilder, Sterne, „Bilder zeigen“.
- Ohne Familien: Hinweis, dass keine Prompts einander genug ähneln.

## 4. API

- `GET /api/prompts/families?offset=&limit=`: Familien (größte zuerst), je Familie
  Bezugsfassung und Fassungen mit Hash, Text, Bildern, bewerteten Bildern, mittleren
  Sternen, abgelehnten, Beispielbildern und Änderungen.
- `POST /api/prompts/files` `{hashes}`: die Dateien der Bilder dieser Prompt-Texte (bis
  5000), für „Alle Bilder“.

## 5. Später

- Unterschiede gegen Bewertung: Innerhalb einer Familie ist ein Austauschteil ein
  sauberer Vergleich (alles andere bleibt gleich). Je Änderung über alle Familien die
  mittleren Sterne mit und ohne. Lohnt erst mit Bewertungen.
- Verkettung: Union-Find kann über Zwischenglieder sehr verschiedene Texte verbinden.
  Bei großen Katalogen beobachten; notfalls nur Texte mit Ähnlichkeit zur Bezugsfassung.
