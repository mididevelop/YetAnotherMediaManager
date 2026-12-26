# Prompt-Auswertung

Was die Prompts über den Katalog verraten. Nur in Katalogtypen mit Prompts („KI-Bilder“,
„Gemischt“). Nichts wird geändert; jeder Eintrag führt zu seinen Bildern im Katalog
(„← Zurück zu den Prompts“ führt zurück).

## 1. Generator-Filter

Hinter „Filter ▾“ die aufklappbare Gruppe „🎛 Generator“ (wie „📷 Aufnahme“):

- Modell und Sampler: Auswahl aus den Werten der Prompts mit der Zahl ihrer Bilder.
- Steps und CFG: Bereich von–bis, beide Grenzen eingeschlossen, offen wenn leer.
- Bilder ohne Prompt oder ohne den Wert fallen heraus, sobald etwas gesetzt ist.
- Zugeklappt erscheinen gesetzte Werte als Chips („🎛 sdxl“, „Steps 20 – 30“, „CFG ≤ 7“).
- Filterfelder: `prompt_model`, `prompt_sampler`, `steps_from`, `steps_to`, `cfg_from`,
  `cfg_to` (auch in gespeicherten Filtern).

## 2. Auswertung (Prompts-Tab, „📊 Auswertung …“)

### Generator

Je Modell, Sampler, Steps und CFG: Bilder, mittlere Sterne der bewerteten (nicht
abgelehnten) Bilder, Anteil guter Bilder (ab 4 Sternen) und Anteil abgelehnter (ab 30 %
rot). Ein Klick auf den Wert zeigt seine Bilder (alle Bewertungen, mit abgelehnten).

### Phrasen

- Phrasen eines Prompts: die durch Komma (auch `;`, `|`, Zeilenumbruch, `BREAK`, Satzende)
  getrennten Teile, ohne Gewichte und Klammern (`(red hair:1.3)` → `red hair`), klein
  geschrieben; LoRAs als `lora:<name>`. Teile mit mehr als vier Wörtern geben ihre Wörter
  (ab vier Buchstaben, ohne Füllwörter), damit auch Sätze (Flux) etwas beitragen.
- Verglichen werden gute Bilder (ab 4 Sternen, nicht abgelehnt) und abgelehnte. Eine
  Phrase neigt zu einer Seite, wenn ihr Anteil dort mindestens 1,5-mal so groß ist
  (geglättet), bei mindestens fünf Bildern. Je Seite die 30 deutlichsten.
- Gebraucht werden je mindestens zehn gute und zehn abgelehnte Bilder mit Prompt.
- Ein Klick sucht die Phrase im Prompt („Prompt enthält“, als Phrase in Anführungszeichen).

### Passung

- Braucht die Inhaltssuche (`clip`-Extra).
- Die Analyse der Inhaltssuche kodiert auch die Prompt-Texte: je Text (`effective_hash`)
  ein SigLIP-Vektor aus dem Hauptteil (`core`, bereinigt; SigLIP liest 64 Token), Tabelle
  `prompt_clip_embeddings`. Vektoren eines anderen Modells oder nicht mehr gelesener
  Texte werden dabei verworfen.
- Passung eines Bildes: Kosinus-Ähnlichkeit seines Vektors mit dem seines Prompts.
- Hat der Prompt Variantengruppen `{a|b}`, zählt statt der Vorlage der Text mit den
  Alternativen, die das Bild zeigt (seit 2026-12-18, `specs/prompt-abdeckung.md`
  Abschnitt 10b, Tabelle `prompt_variant_embeddings`).
- Rohwerte langer Prompts sind klein und je Prompt verschieden, daher wird ein Bild mit
  den anderen Bildern desselben Prompt-Textes verglichen (robuster z-Wert aus Median und
  MAD, ab vier analysierten Bildern), sonst mit allen Bildern mit Prompt.
- Ab z ≤ −2,5 passt ein Bild auffällig schlecht. Abgelehnte Bilder werden nicht genannt,
  ebenso Bilder, die als einzige ihren Prompt-Text haben (ein langer Prompt allein ergibt
  niedrige Werte, ohne Vergleich; seit 2026-12-18).
- Der Dialog zeigt die auffälligsten (bis 60 Vorschaubilder, bis 500 im Katalog);
  „Fehlende analysieren“ startet die Analyse, wenn Bilder oder Prompt-Texte fehlen.

## API

- `GET /api/prompts/generators`, `GET /api/prompts/phrases`
- `GET /api/search/prompt-fit` (503 ohne `clip`-Extra)

## Später

Ideen für Erweiterungen (Absicherung der Phrasen, Rangliste, Familien × Bewertung, …):
`specs/prompt-auswertung-ideen.md`.
