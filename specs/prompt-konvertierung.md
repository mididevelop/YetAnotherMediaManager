# Prompt-Konvertierung nach SDXL verbessern

Stand 2026-12-19 (YAMM 0.105.0), umgesetzt (Schritte 1–5; Beispiele aus dem Katalog vorerst aus). Wunsch: Ein für SDXL umgewandelter Prompt soll
möglichst nichts verlieren, was SDXL versteht, und das Bild besser treffen. Betrifft
`prompt_manager/convert.py` (Mechanik, ohne Datenbank), `captioner/model.py` (Modell),
`captioner/conversion.py` (Lauf) und `PromptSuggestions.tsx`. Weiterhin gilt: Ergebnisse
sind Vorschläge in `prompt_suggestions`, nie im Sidecar; nur Katalogtypen mit Captioner.

## 1. Heute und was dabei verloren geht

`convert_prompt` entfernt mit `strip_syntax` zuerst alles Syntaktische und lässt dann den
ganzen Text vom Modell (Qwen3-VL 2B, ohne Bild, greedy) umschreiben. Für SDXL heißt das:

| Verlust | Ursache |
|---|---|
| Gewichte `(red hair:1.3)` | `strip_syntax`, obwohl SDXL-Oberflächen sie lesen |
| LoRA-Tags | ebenso; `_dropped` meldet sie sogar als „Entfällt“ |
| Variantengruppen `{a\|b}`, Wildcards `__x__` | `_BRACKETS` löscht `{}`, übrig bleibt `a\|b` |
| Midjourney-Parameter im Original (`--ar 2:3 --no text`) | gehen als Text ans Modell |
| Stichwort-Prompts (aus SD/SDXL) | werden unnötig umformuliert, Details gehen verloren |
| Länge | `MAX_LENGTH` = 2000 Zeichen; CLIP liest je Abschnitt 75 Token |
| Generator-Werte | CFG eines Flux-Originals (1–3,5) passt nicht zu SDXL |

## 2. Probe vor dem Umbau

In `ki-test` 20 Prompts (je etwa ein Drittel Stichworte, Sätze, mit `{a|b}`) mit dem
heutigen Stand umwandeln und festhalten: Zeit je Prompt, Token, verlorene Inhaltswörter
(Abschnitt 6), SigLIP-Ähnlichkeit zum Bild. Dieselben Prompts nach jedem Schritt erneut;
Ergebnisse unter „Probe“ hier nachtragen. Schritt 5 und 6 bleiben nur, wenn sie messbar
helfen.

## 3. Mechanik (`convert.py`, ohne Datenbank, alle Ziele)

### 3.1 Midjourney-Parameter des Originals

- Vor allem anderen aus dem Text gelöst (Muster wie `coverage._MJ_PARAM`).
- `--ar`/`--aspect W:H`: Seitenverhältnis, wenn der Prompt keine Bildgröße hat.
- `--no a, b`: an den Negativ-Prompt angehängt (ohne doppelte Einträge).
- `--seed n`: Seed, wenn keiner da ist.
- Alle anderen (`--stylize`, `--chaos`, `--v`, `--style`, `--q`, `--weird`, …) stehen
  unter „Entfällt“.

### 3.2 Variantengruppen und Wildcards bleiben erhalten

- `{…|…}` (auch mit `2$$`, Gewichten der Alternativen) und `__name__` werden vor dem
  Umschreiben durch Marken `⟦1⟧`, `⟦2⟧`, … ersetzt und danach wörtlich zurückgesetzt.
  Die Alternativen selbst werden nicht umformuliert.
- Die Anweisung an das Modell nennt die Marken („keep the markers ⟦n⟧ unchanged“).
  Fehlt eine Marke in der Antwort, wird die Gruppe ans Ende gehängt und der Hinweis sagt
  „Variantengruppe angehängt“.
- Für Flux und Midjourney gilt dasselbe: Eine Vorlage bleibt eine Vorlage.

### 3.3 Stil des Originals

`prompt_style(text, model) -> Style.KEYWORDS | Style.SENTENCES`:

- `KEYWORDS`, wenn mindestens 70 % der Komma-Teile höchstens sechs Wörter haben und der
  Text höchstens einen Satz (Satzende mit `.`, `!`, `?` gefolgt von Großbuchstabe) enthält.
- Sonst `SENTENCES`. Gezählt wird ohne Midjourney-Parameter, Gewichte und LoRAs; eine
  Variantengruppe zählt als ein Wort. Ohne Teile (nur LoRAs) gilt `KEYWORDS`.
- Das Feld `model` des Prompts entscheidet nur nahe der Schwelle (Abstand < 0,1):
  `flux`, `midjourney`, `dall`, `imagen`, `gpt` → Sätze; `sdxl`, `sd1`/`sd2`, `pony`,
  `illustrious`, `noob`, `stable diffusion` → Stichworte.
- Schwellen als Konstanten (`KEYWORD_SHARE`, `KEYWORD_WORDS`, `STYLE_MARGIN`), an der
  Probe nachgestellt.

### 3.4 Weg ohne Modell (Ziel SDXL, Stil `KEYWORDS`)

- Kein Modellaufruf. Der Text bleibt wie geschrieben, mit Gewichten, LoRA-Tags,
  `BREAK`, A1111-Klammern (`[a|b]`, `[a:b:0.5]`) und Variantengruppen.
- Aufgeräumt wird nur: Leerraum, doppelte Kommas, doppelte Phrasen (die erste bleibt).
- Hinweis „Ohne Modell übernommen (schon Stichworte)“. Das Ergebnis kommt sofort, das
  Modell muss nicht geladen werden (`needs_model`; ein Lauf lädt es nur, wenn ein Ziel
  es braucht). In `prompt_suggestions.model` steht dann nichts.
- Der Auftrag geht weiter über die Warteschlange des Captioners und braucht dessen
  Verfügbarkeit (Katalogtyp, `clip`-Extra), auch wenn das Modell nicht geladen wird.

### 3.5 Gewichte und LoRAs beim Weg mit Modell (Ziel SDXL, Stil `SENTENCES`)

- Vor `strip_syntax` werden `(phrase:w)` und `((phrase))` als Liste `(phrase, w)`
  gemerkt (`((x))` = 1,21, `[x]` = 0,91 wie A1111).
- Steht eine solche Phrase im Ergebnis als ganzes Komma-Teil oder an Wortgrenzen, bekommt
  sie ihr Gewicht zurück: `(phrase:w)`, auf zwei Stellen. Gewichte 1,0 entfallen.
- LoRA-Tags werden am Ende wieder angehängt, in der Reihenfolge des Originals. Der Hinweis
  sagt „LoRAs übernommen – passen sie zum Zielmodell?“ statt „Entfällt“.
- Für Flux und Midjourney bleibt es beim Entfernen.
- Der Negativ-Prompt geht bei SDXL auf beiden Wegen nur durch das Aufräumen von 3.4
  (Gewichte bleiben); dazu kommen die Einträge von `--no` des Originals.

### 3.6 Wiederholungen (alle Ziele, beide Wege)

Nachtrag 2026-12-19: Manche Prompts enthalten Teile doppelt (hintereinander oder später noch
einmal kopiert). In `ki-test` 6 von 117 Prompts, bis 168 von 511 Wörtern:

- ein Abschnitt kommt später noch einmal, mit anderem Text dazwischen (27 bis 104 Wörter);
- der Anfang des Prompts wird am Ende neu begonnen und abgeschnitten;
- derselbe Satz zweimal hintereinander, Stottern ohne Trenner („A photo of A photo of“).

`remove_repeats` läuft vor allem anderen (nach den Midjourney-Parametern), auch für die
Stilerkennung (`needs_model`):

- Ein Lauf von mindestens 6 Wörtern (`MIN_REPEAT_WORDS`), der schon vorkam, fällt an der
  späteren Stelle weg; die erste bleibt.
- Ein Lauf von mindestens 3 Wörtern (`MIN_STUTTER_WORDS`) direkt hinter sich selbst fällt
  weg, aber nur ohne Satzzeichen dazwischen: „a red dress, a red dress hem“ bleibt.
- Verglichen wird ohne Groß-/Kleinschreibung und Satzzeichen, Zeilenumbrüche zählen nicht.
  Gewichte zählen mit: Eine wörtliche Kopie von `(x:1.3)` fällt weg, `x … (x:1.2)` ist
  Betonung und bleibt.
- Ein Lauf, der Klammern, Gruppen oder LoRA-Tags zerschneiden würde, bleibt.
- Hinweis „Wiederholung entfernt (N Wörter)“, `details.repeated` = N. Der Original-Prompt
  und das Sidecar bleiben unverändert.
- Geprüft an `ki-test`: Die entfernten Läufe sind echte Kopien (dazu ein Satz aus 18
  Wörtern, der zweimal mit anderem Zeilenumbruch steht); keine Fehltreffer.

## 4. Länge (Ziel SDXL)

- Gezählt wird mit dem CLIP-Tokenizer (`openai/clip-vit-large-patch14`, nur der
  Tokenizer, einige MB in den Modellordner des Captioners, `captioner/tokens.py`; nur
  geladen, wenn ein Lauf SDXL umwandelt). Ohne ihn (kein `clip`-Extra, offline) wird
  geschätzt: 1,1 je Wort und 1 je Satzzeichen (an zwei Beispielen 9 statt 9 und 20 statt
  18). Gezählt wird ohne Gewichte, LoRA-Tags und `BREAK`; eine Variantengruppe zählt wie
  ihre längste Alternative, eine Wildcard mit ihrem Namen.
- Bis 75 Token: nichts. 76–150: `BREAK` nach dem letzten Teil, der noch ganz in die
  ersten 75 passt, sofern der Prompt kein eigenes `BREAK` hat; Hinweis „119 Token: BREAK
  nach dem ersten Abschnitt gesetzt“. Ist schon der erste Teil länger, bleibt der Text.
  Über 150: nur der Hinweis „180 Token: über 150 wirkt der Rest kaum“.
- Gilt auf beiden Wegen (mit und ohne Modell). `MAX_LENGTH` bleibt als Sicherung, die
  Token-Zahl wird mit dem Vorschlag gespeichert.

## 5. Generator-Werte und Bildgröße (Ziel SDXL)

- Bildgröße: das Seitenverhältnis des Originals (oder aus `--ar`) auf die nächste
  SDXL-Auflösung eingerastet: 1024×1024, 1152×896, 1216×832, 1344×768, 1536×640 und
  hochkant umgekehrt.
- Stammt das Original aus SDXL (Stil `KEYWORDS` und `cfg_scale` ≥ 4), bleiben Sampler,
  Steps und CFG; fehlende Steps oder Sampler werden mit den Vorgaben gefüllt. Sonst
  Vorschlag CFG 6, 30 Steps, Sampler `DPM++ 2M Karras`; der Hinweis nennt die alten Werte,
  die sich ändern („Für SDXL: CFG 3,5 → 6, Steps 20 → 30“). Ohne Bildgröße und `--ar`
  bleibt die Größe leer.
- Seed wird nie übernommen (anderes Modell, anderes Bild).

## 6. Weg mit Modell

### 6.1 Das Bild sieht mit

- `Rewriter.rewrite(instruction, text, image: Image | None = None, sample: bool = False)`;
  `VlmCaptioner` legt das Bild (Seite `<Captions> ImageSize`) vor den Text.
- Für alle Ziele, nicht nur SDXL (gleiche Kosten, Midjourney und Flux profitieren
  ebenso). Die Anweisung wird ergänzt: „The image shows the result of the prompt. Keep
  what the prompt asks for; where the image shows a detail clearly, prefer its wording.
  Invent nothing that is neither in the prompt nor in the image.“
- Ohne lesbares Bild (Video, PDF, fehlende oder kaputte Datei) wie bisher nur Text.
- Das Bild wird nur gelesen, wenn ein Ziel das Modell braucht.
- Seit der Probe (unten) nur mit `<Captions> ConvertWithImage On`; Vorgabe aus, weil das
  Bild die Texte nicht verbessert und die Zeit fast verdoppelt.

### 6.2 Kandidaten und Auswahl

- `<Captions> ConvertCandidates` (Vorgabe 1 = ein Kandidat, greedy wie bisher; ab 2
  sind die weiteren gesampelt, `temperature` 0,7, `top_p` 0,9). Vorgabe 1, weil ein
  Aufruf auf der CPU schon Minuten dauert (Probelauf 2026-12-19: SDXL-Prompt 201 s);
  mehr erst, wenn das Modell schneller läuft (Notizbuch: Captioner auf der GPU).
- Auch mit einem Kandidaten gelten Erhalt und Hinweis auf fehlende Wörter (unten); die
  Auswahl entfällt dann.
- Inhaltswörter des Originals (`content_words`): Wörter ab vier Buchstaben ohne
  Stoppwörter der Abdeckung, ohne eigene Füllwörter (`_FILLER`, englisch und deutsch:
  `that`, `with`, `main`, `diese`, …) und ohne technische Wörter (`coverage.is_technical`);
  Variantengruppen zählen nicht (sie kommen wörtlich zurück). Grundform: Plural-`s` (nicht
  `ss`) und ein `e` am Ende ab (`faces`/`face`, `dresses`/`dress`). Erhalt = Anteil, der im
  Kandidaten vorkommt.
- Doppelte Antworten zählen einmal (`candidates` = verschiedene Antworten).
- Kandidaten unter 50 % Erhalt fallen heraus (bleibt keiner, zählt der beste Erhalt).
  Ursprünglich 80 %, gesenkt nach der zweiten Probe (`MIN_KEPT`).
- Unter den übrigen gewinnt die höchste SigLIP-Ähnlichkeit (Textvektor des Kandidaten,
  ohne Syntax, Gruppen mit der längsten Alternative, gegen `image_clip_embeddings` des
  Bildes). Nur ein Bildvektor des Modells der Inhaltssuche zählt
  (`<Search> Model`); die Ähnlichkeit wird auch bei einem Kandidaten gespeichert. Ohne
  Bildvektor, ohne `clip`-Extra oder wenn das Kodieren scheitert: der höchste Erhalt.
- Fehlen dem Sieger Inhaltswörter, nennt sie der Hinweis („Fehlt: lantern, fog“, höchstens
  acht). Angehängt wird nichts.

### 6.2a Mängel und ein zweiter Versuch

Die Probe nach der Veröffentlichung (2026-12-19, vier Prompts aus `ki-test`) zeigte, dass das
2B-Modell die SDXL-Vorgabe bei langen Vorlagen oft nicht einhält: eine Antwort ganz ohne
Kommas, eine in ganzen Sätzen, eine mit 241 Token und nur 45 % Erhalt. Deshalb prüft
`answer_flaws` jede Antwort (vor Gewichten und Gruppen; ein Gruppen-Marker zählt als ein
Wort):

- SDXL: „keine Kommas“ (mehr als `SDXL_ITEM_WORDS` = 8 Wörter, kein Trenner), sonst „ganze
  Sätze statt Stichwörtern“ (ein Eintrag zwischen Komma, Semikolon, Zeilenende, `BREAK` oder
  Satzende hat mehr als 8 Wörter); „N Wörter statt höchstens 60“ ab mehr als
  `SDXL_LONG_WORDS` = 75 Wörtern.
- Jedes Ziel: „nur N % des Inhalts behalten“ unter `MIN_KEPT`.

Seit dem Umbau in 6.2b wird für SDXL die aufgeräumte Antwort geprüft. Hat die Vorlage mehr
als 75 Inhaltswörter, sinkt die verlangte Hälfte im selben Verhältnis (`least_kept`): 75
Wörter können von 300 nicht die Hälfte behalten. Der angezeigte Erhalt bleibt der echte.

Hat die gewählte Antwort Mängel, wird einmal neu gezogen (gesampelt): Die Anweisung bekommt
„Your last answer to this was not right.“ und je Mangel einen Satz (Kommas setzen, keine
Sätze, höchstens 60 Wörter, Inhalt behalten). Die Auswahl nimmt dann zuerst Antworten ohne
Mängel, danach solche mit genug Erhalt, sonst den besten Erhalt; darunter entscheidet wie
oben SigLIP. Ein zweiter Versuch kostet einen weiteren Modellaufruf, aber nur bei
mangelhaften Antworten.

Hinweise: „Neu gezogen: die erste Antwort hatte Mängel“ oder „Mängel (auch neu gezogen):
…“; `details.flaws` (deutsche Beschreibungen) und `details.retried`. Die Oberfläche zeigt
die Mängel als gelbe Marke („besser von Hand nacharbeiten“), einen geglückten zweiten
Versuch als Marke „neu gezogen“.

Dauer der Modellaufrufe: In der Probe nach 0.107.0 brauchte ein Aufruf im laufenden Server
einmal rund 40 Minuten statt 1–2: nur 1,4 von 6 Threads ausgelastet, der Kernel mit der
dreifachen Rechenzeit. Nachstellen ließ es sich nicht (lokal, im Container, im selben
Ablauf mit uvloop und SigLIP und im neu gestarteten Server jeweils normal schnell);
vermutlich bekam die WSL-VM zu wenig Rechenzeit von Windows. Seitdem schreibt jeder
Aufruf des Bildmodells eine Zeile ins Log (`model call (rewrite, drawn): 128.0 s,
160 tokens (1.25/s), 5.9 of 6 cores, kernel 2%`, `CallTiming`); als Warnung, wenn er
länger als 30 s dauert und der Kernel mindestens 25 % der CPU-Zeit nimmt oder weniger als
die Hälfte der torch-Threads beschäftigt ist. Die CPU-Zeit ist die des ganzen Prozesses.
- Beobachtung beim Testen: Wird ein Satz zu SDXL-Stichworten, fallen seine Verben fast
  immer weg („Fehlt: stands, holds“). Ob das den Hinweis zu oft füllt und die 80 % zu
  streng macht, zeigt die Probe; notfalls Verben (`-ing`, häufige Verben) ausnehmen.

### 6.2b Aufräumen und Abschnitte (nur SDXL)

Lange Vorlagen blieben die Schwäche des 2B-Modells (Fließtext, endlose Wiederholung). Seit
das Modell auf der GPU nur 1–2 s je Antwort braucht, sind mehrere kurze Aufrufe besser als
ein langer.

- **Aufräumen** (`keyword_items`): Zeilen, Aufzählungszeichen und Satzenden trennen Einträge;
  Gewichte und Klammern der Antwort fallen weg (das Modell hat keine gesehen, sie sind
  erfunden; die echten setzt `apply_weights` danach). Einträge über 8 Wörter werden an
  Bindewörtern (`and`, `with`, … entfallen) und Präpositionen (beginnen den nächsten Eintrag)
  geteilt, ohne solche an einem Gruppen-Marker. Artikel und Pronomen am Anfang entfallen. Ein
  Eintrag, dessen Wörter alle in einem früheren Eintrag stehen, ist eine Wiederholung.
- **Abschnitte** (`_sections`): Eine Vorlage über `SDXL_SECTION_WORDS` = 60 Wörter wird an
  Satzenden (überlange Sätze an Kommas) in etwa gleich lange Abschnitte geteilt; jeder ist ein
  eigener Aufruf mit eigener Anweisung und einem Anteil an den 75 Wörtern (mindestens 15).
- **Kürzen** (`_shorten`): höchstens 75 Wörter, reihum aus allen Abschnitten, damit das Ende
  der Vorlage nicht verloren geht. Einträge mit Gruppen-Marker oder gewichteter Phrase
  bleiben immer, auch darüber hinaus.

Messung 2027-01-02 (`ki-test`, 24 Prompts von 117 bis 3622 Zeichen, 3 Kandidaten, GPU; nachher
drei Läufe):

| | vorher | nachher |
|---|---|---|
| Ergebnisse mit Mängeln | 10 | 1, 0 und 0 |
| über 150 Token | 6 | 0 |
| meiste Token | 317 | 133 |
| Erhalt (Median) | 0,635 | 0,635, 0,62 und 0,63 |
| Ähnlichkeit zum Bild (Mittel) | 0,137 | 0,133, 0,136 und 0,134 |
| Zeit je Prompt (Median) | 4,6 s | 5,0, 4,9 und 4,7 s |

Der Gewinn ist die Form, nicht der Inhalt: Erhalt und Ähnlichkeit bleiben im Rahmen der
Streuung gleich. Sehr lange Vorlagen behalten weniger (2484 Zeichen: 0,42 → 0,30; 3622
Zeichen: 0,55 → 0,25), weil die alten Ergebnisse dort 110–181 Wörter lang waren. Sie brauchen
auch mehr Aufrufe (bis 27, meist 12–21 s, einmal 56 s). Drei der 24 Prompts (ab 1589
Zeichen) behalten weniger als die Hälfte und gelten nur wegen `least_kept` nicht als
mangelhaft.

### 6.2c Erfundenes (nur SDXL)

Messung 2027-01-02 auf dem Debian-Server (Katalog `yamm`, 25 Prompts, 1 Kandidat): Bei
Vorlagen bis 25 Wörter waren 74 % der Einträge erfunden („bokeh background“, „flowing
fabric“), bei 26–60 Wörtern 7 %, darüber 2 %. Der Erhalt merkt das nicht, er zählt nur
Fehlendes.

- **Entfernen** (`invented_items`): Ein Eintrag, der kein Wort mit der Vorlage gemeinsam hat
  (Grundform oder gleicher Wortanfang ab vier Buchstaben, ohne Stoppwörter), fällt vor dem
  Kürzen weg; der Hinweis nennt ihn („Erfundenes entfernt: …“). Auch ein reines Synonym
  fällt so weg, deshalb der Hinweis. Ein Eintrag, der nur teilweise neu ist, bleibt.
- Nicht, wenn das Modell das Bild sieht (es darf dann Sichtbares nennen), und nicht, wenn die
  Antwort unter `MIN_SAME_LANGUAGE` = 25 % Erhalt liegt: Dann ist sie wohl eine Übersetzung.
- **Kurze Vorlagen** (bis `SDXL_SHORT_WORDS` = 25 Wörter): Behält das Ergebnis weniger als
  75 % des Inhalts oder hat es Mängel, wird der eigene Wortlaut der Vorlage genommen, in
  Einträge geteilt („Kurze Vorlage: eigener Wortlaut statt der Antwort des Modells“).

Danach (dieselben Prompts und 34 weitere bis 60 Wörter): höchstens 1 %. Gemessen ist das mit
derselben Regel, die auch entfernt; was sie nicht erkennt, zählt nicht mit. Grenzen:

- Teilweise Erfundenes bleibt: „dramatic lighting“, wenn die Vorlage „natural lighting“ sagt.
- Der eigene Wortlaut wird nur genommen, wenn er sich in Einträge teilen lässt. Vier der 18
  kurzen Vorlagen der zweiten Stichprobe behielten deshalb nur 56–70 % des Inhalts.

### 6.3 Beispiele aus dem Katalog

- Bis zu zwei Prompts desselben Katalogs als Stilmuster in der Anweisung: Stil
  `KEYWORDS`, höchstens 75 Token, Bild mit mindestens 4 Sternen und nicht abgelehnt,
  anderer `effective_hash`; die nächsten SigLIP-Nachbarn des Bildes zuerst.
- Ohne Bildvektor oder ohne passende Prompts: keine Beispiele.
- Die Beispiele zeigen den Stil, nicht den Inhalt; die Anweisung sagt das ausdrücklich.
- Nur bei SDXL mit Modell und nur mit Bildvektor des Modells der Inhaltssuche; gezeigt
  ohne Syntax, Variantengruppen mit der längsten Alternative (`example_text`). Gesucht
  wird unter den 60 nächsten gut bewerteten Bildern (`EXAMPLE_SCAN`).
- `<Captions> ConvertExamples` (Anzahl, 0 = aus) ist **vorerst 0**: Die Probe am
  2026-12-19 fand in `ki-test` für keinen der 5 Prompts ein Beispiel. Von 117 Bildern mit
  Prompt haben 7 mindestens 4 Sterne, davon 3 mit Stichwort-Prompts, alle über 75 Token
  (97, 102, 149). Ein Gewinn lässt sich so nicht messen; neu bewerten, wenn es gut
  bewertete kurze Stichwort-Prompts gibt. Die Grenze von 75 Token bleibt, weil längere
  Beispiele genau die Länge vormachen, die die SDXL-Anweisung vermeiden soll.
- `details.examples`: wie viele Beispiele gezeigt wurden.

## 7. Speicherung

- Neue Spalte `prompt_suggestions.details JSONB NULL` (Migration `f6b8d0e2a457`; nicht in
  die echten Kataloge einspielen, bevor sie released ist). `tokens` und `generator` nur bei
  SDXL, leere Werte fehlen; `candidates`, `similarity`, `kept` und `missing` kommen mit
  Schritt 3. Vorschläge von vorher haben keine `details`:
  `{"path": "mechanical"|"model", "style": "keywords"|"sentences", "tokens": 68,
  "generator": {"width": 1216, "height": 832, "cfg": 6, "steps": 30, "sampler": "…"},
  "candidates": 1, "similarity": 0.142, "kept": 0.93, "missing": ["lantern"]}`.
- `notes` bleibt der deutsche Hinweistext; `model` ist bei `mechanical` leer.

## 8. Oberfläche (`PromptSuggestions.tsx`)

- Unter dem SDXL-Vorschlag eine Zeile: Token („68 Token“, ab 76 orange, ab 151 rot),
  Generator-Vorschlag („1216 × 832 · CFG 6 · 30 Steps“, mit Kopierknopf), Marke
  „ohne Modell“ beim mechanischen Weg.
- Fehlende Wörter als kleine graue Marken.
- Umgesetzt in `PromptSuggestions.tsx` mit `promptSuggestion.ts` (ohne React, mit Tests):
  Der Kopierknopf der Werte kopiert sie wie die Parameterzeile von Automatic1111
  („Steps: 30, Sampler: DPM++ 2M Karras, CFG scale: 6, Size: 1216x832“). Die Hinweise
  lassen weg, was die Marken schon zeigen („Fehlt: …“, „Ohne Modell übernommen …“);
  Vorschläge ohne `details` (von vorher) zeigen die Hinweise wie bisher.
- Der Hinweistext der SDXL-Zeile („Stichworte, Negativ-Prompt bleibt getrennt“) wird zu
  „Stichworte mit Gewichten und LoRAs, Negativ-Prompt getrennt“.

## 9. Schritte

1. Mechanik 3.1–3.4 und LoRA/Gewichte 3.5 in `convert.py`, mit Tests (je Verlust aus
   Abschnitt 1 ein Fall, dazu verschachtelte Gewichte, `2$$`-Gruppen, fehlende Marke).
2. Länge (4) und Generator-Werte (5), Spalte `details` (Migration), API gibt `details`
   mit aus.
3. Bild und Kandidaten (6.1, 6.2): `Rewriter`-Protokoll, `VlmCaptioner`, Auswahl in
   `conversion.py` (braucht Session für Bildvektor und Datei). Probe wiederholen.
4. Beispiele aus dem Katalog (6.3). Probe wiederholen; bleibt nur bei messbarem Gewinn.
5. Oberfläche (8), `CLAUDE.md` (captioner, Punkt Konvertierung) und Changelog.

## 10. Später

- Eigene Ziele für SDXL-Abkömmlinge mit Danbooru-Tags (Pony: `score_9, score_8_up, …`;
  Illustrious), oder ein Präfix je Katalog in `<Captions>`.
- Zwei Texte für die beiden SDXL-Textencoder (`text_l` Stichworte, `text_g` Satz) für
  ComfyUI.
- Kandidaten mit den gut bewerteten Phrasen des Katalogs gewichten
  (`specs/prompt-auswertung.md`, Phrasen).
- Mechanischen Weg ohne Bild je `effective_hash` nur einmal rechnen, wenn viele Bilder
  denselben Text teilen.

## Probe

2026-12-19 nach Schritt 3 (`var/messung/konvertierung_probe.py`, Bericht
`var/messung/20261219-122250-probe/`): `ki-test`, 5 Prompts in Sätzen (261–3301 Zeichen),
Ziel SDXL, 1 Kandidat, `huihui-ai/Huihui-Qwen3.5-2B-abliterated` auf der CPU (WSL),
Bild 448 px, SigLIP `google/siglip2-base-patch16-224`.

| Weg | Zeit (Median) | Erhalt | Ähnlichkeit zum Bild | Token |
|---|---|---|---|---|
| ohne Bild | 99 s | 1,00 | 0,1161 | 105 |
| mit Bild | 189 s | 1,00 | 0,1123 | 189 |
| Original | – | – | 0,1140 | – |

- Das Bild hilft nicht: Die Ähnlichkeit ist im Mittel gleich (Unterschiede je Prompt
  −0,005 bis +0,046, der große nur beim längsten Prompt), die Zeit fast doppelt so lang.
  Mit Bild schreibt das Modell eher den Originaltext ab, teils in ganzen Sätzen
  („The main subject is …“), und die Texte werden länger (Median 189 statt 105 Token).
- Ohne Bild lässt das Modell bei drei von fünf Prompts nur Artikel und Präpositionen weg,
  **ohne Kommas** („portrait of a woman 30 years old narrow face fair skin …“): für SDXL
  schlecht trennbar und keine echten Stichworte.
- Die Länge wird nicht gekürzt: drei von fünf Ergebnissen haben mehr als 150 Token.
- Verben fallen kaum weg (Erhalt meist 1,0), weil das Modell wenig umformuliert; nur beim
  sehr langen Prompt (3301 Zeichen) fehlen viele Wörter, dort ist die Liste im Hinweis
  ohnehin auf acht gekürzt. Die 80-%-Grenze ist damit unkritisch.
- Die SigLIP-Ähnlichkeiten liegen alle eng um 0,1; als Auswahl zwischen Kandidaten
  trennt sie wenig.

Zweite Probe mit der neuen SDXL-Anweisung (unten), nur ohne Bild, dieselben 5 Prompts
(`var/messung/20261219-125247-probe/`):

| Weg | Zeit (Median) | Erhalt | Ähnlichkeit zum Bild | Token |
|---|---|---|---|---|
| ohne Bild, alte Anweisung | 99 s | 1,00 | 0,1161 | 105 |
| ohne Bild, neue Anweisung | 140 s | 0,60 | 0,1301 | 95 |

- Vier von fünf Ergebnissen sind jetzt echte Stichwortlisten mit Kommas (12–33 Kommas,
  25–62 Wörter); eins (#62, 135 Wörter) ist weiter ohne Kommas und zu lang.
- Die Ähnlichkeit zum Bild steigt (Median 0,1161 → 0,1301, über dem Original 0,1140).
- Kürzen kostet Inhaltswörter: Erhalt im Median 0,60. Teils Füllwerk („stunningly“,
  „perfect“), teils echter Inhalt (#87 verliert „side view“, „sitting“, „antique chair“,
  „endless field“). Der Hinweis „Fehlt: …“ ist damit nützlich, aber die 80-%-Grenze passt
  nicht mehr: Mit mehreren Kandidaten würde sie die wortreichen, schlechteren bevorzugen.
  Daher auf 50 % gesenkt (2026-12-19).
- Zeiten schwanken (62–205 s) und hängen an der Antwortlänge.

Folgerungen (umgesetzt 2026-12-19): Bild nur mit `<Captions> ConvertWithImage On`
(Vorgabe aus); die SDXL-Anweisung verlangt Stichworte und Phrasen von einem bis vier
Wörtern, jedes durch Komma getrennt, höchstens 60 Wörter (`SDXL_MAX_WORDS`). Schritt 4
(Beispiele aus dem Katalog) erst danach prüfen, weil Beispiele genau Komma-Stil und Länge
zeigen würden.
