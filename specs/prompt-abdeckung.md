# Prompt-Abdeckung

Stand 2026-12-18 (YAMM 0.104.0). Alle drei Stufen umgesetzt: Lightbox (0.101.0), Varianten auf der Prompt-Karte (0.102.0), Abschnitt „Abdeckung“ der Auswertung (0.103.0); danach die offenen Punkte aus Abschnitt 10 (weitere Schreibweisen, Passung je Variante, deutsche Prompts). Wunsch: sehen, welche Teile eines Prompts ein
Bild umsetzt und welche das Modell übergangen hat. Ergänzt die Passung
(`specs/prompt-auswertung.md`), die nur eine Zahl je Bild liefert. Nur lesend: nichts am
Bild, Prompt oder Sidecar wird geändert. Nur in Katalogtypen mit Prompts („KI-Bilder“,
„Gemischt“), braucht die Inhaltssuche (`clip`-Extra).

## 1. Ausgangslage

- Die Passung vergleicht das Bild mit dem Vektor des ganzen Prompts. SigLIP liest davon
  nur die ersten 64 Token; die Prompts in `ki-test` sind im Median 93 Wörter lang. Was
  hinten steht (Kleidung, Hintergrund, Schmuck), geht in die Passung gar nicht ein.
- `prompt_phrases` (`insights.py`) zerlegt Prompts für die Phrasen-Auswertung: Komma-Teile
  bis vier Wörter bleiben ganz, längere Teile zerfallen in Einzelwörter. Für die
  Abdeckung taugen Einzelwörter nicht (siehe Probe).
- `content_matrix` (`tag_suggestions.py`) bewertet schon Texte gegen Bilder als z-Wert
  gegen eine Stichprobe des Katalogs (`baseline_vectors`, bis 1000 Bilder). Das lässt
  sich wiederverwenden.
- 23 von 93 Prompt-Texten in `ki-test` enthalten Varianten der Form `{a|b}`
  (Midjourney-Permutationen). Das Sidecar speichert die Vorlage, nicht die gezogene
  Variante. YAMM kennt diese Schreibweise bisher nicht; `_SPLIT` trennt am `|` sogar
  mitten in der Klammer.

## 2. Probe (2026-12-18, `ki-test`, SigLIP 2 des Containers)

Bilder 35, 36, 45, 47, 70: derselbe Prompt mit drei Variantengruppen. z-Wert jeder
Variante gegen den Katalog:

| Bild | vintage bicycle | wrought-iron gate | lace camisole | chambray shirt |
|---|---|---|---|---|
| 35 | **3,89** | 0,82 | −0,32 | **1,83** |
| 36 | 0,68 | **2,64** | 0,01 | **3,39** |
| 45 | 0,72 | **2,21** | 0,30 | **2,22** |
| 47 | 0,59 | **2,32** | 0,16 | **3,09** |
| 70 | 0,30 | **3,33** | 0,44 | **1,94** |

- **Varianten trennen sich klar.** Der Abstand zwischen den Alternativen einer Gruppe
  liegt bei 1,5 bis 3,6 und deckt sich mit dem Bild: 35 zeigt das Fahrrad, die anderen
  das Gitter. Das ist das verlässlichste Signal der Probe.
- **Bild 70 passt inhaltlich.** Die Passung meldet es als auffällig; die Abdeckung zeigt,
  dass es seine Varianten sauber umsetzt (Gitter, Hemd). Die niedrige Passung kommt eher
  daher, dass der Prompt-Vektor beide Alternativen enthält.
- **Einzelwörter sind Rauschen.** „making“, „every“, „against“ oder „full“ landen
  zwischen −2 und +1, ohne etwas zu bedeuten.
- **Häufige Motive liegen bei z ≈ 0.** „a woman“ liegt bei allen Bildern um 0, weil
  jedes Bild im Katalog eine Frau zeigt. Ein z-Wert gegen den Katalog misst also, wie
  *besonders* eine Phrase für das Bild ist, nicht ob sie zu sehen ist.
- **Technik-Angaben sind nicht prüfbar.** „Hasselblad“, „85mm f/1.2“, „8k uhd“,
  „masterpiece“ und „best quality“ geben beliebige Werte.
- Bei Bild 96 (Split-Screen) bestätigen „split view composition“ (2,95) und
  „two side-by-side panels“ (2,06) den Bildaufbau.

Folgerung: Eine Aussage „fehlt“ ist nur im Vergleich belastbar, also zwischen Alternativen
einer Gruppe oder zwischen Bildern desselben Prompts. Gegen den Katalog taugt ein
z-Wert nur für „deutlich zu sehen“.

## 3. Zerlegung in Abdeckungs-Phrasen

`coverage_pieces(text)` in `prompt_manager/coverage.py`, ohne Datenbank, getrennt von
`prompt_phrases` (das bleibt unverändert). Jedes Stück kennt seine Stelle im Text, damit
die Lightbox den Prompt so einfärben kann, wie er geschrieben ist:

1. Variantengruppen `{a|b|…}` (auch verschachtelt nur eine Ebene) werden zuerst
   herausgezogen: je Gruppe eine Liste ihrer Alternativen, im Text ein Platzhalter.
   Weitere Schreibweisen (Abschnitt 10a):
   - Dynamic Prompts: Gewichte einer Alternative (`{0.7::a|0.3::b}`) fallen weg. Eine
     Gruppe, die mehr als eine Alternative zieht (`{2$$a|b|c}`, `{1-2$$ und $$a|b}`), hat
     keine einzelne Wahl: ihre Alternativen sind gewöhnliche Phrasen.
   - A1111 `[a|b]` (Wechsel je Schritt) und `[a:b:0.4]` (Prompt-Editing, `a` geht in `b`
     über) mischen beide Teile ins Bild: jeder Teil ist eine gewöhnliche Phrase.
   - Wildcards `__name__` stehen für einen Wert aus einer Datei, die YAMM nicht kennt:
     Art `wildcard`, grau, nicht bewertet (auch als Alternative einer Gruppe).
2. LoRAs, Gewichte und Klammern weg wie in `clean_prompt`; `::` (Midjourney-Teiler)
   und `BREAK` trennen.
3. Trennen an Komma, Semikolon, Zeilenumbruch und Satzende.
4. Teile über sechs Wörter weiter teilen vor Bindewörtern und Präpositionen, die ein
   neues Motiv anfangen (`with`, `while`, `wearing`, `holding`, `in`, `on`,
   `against`, `beside`, `under`, `from`, `and`; deutsch `mit`, `während`, `trägt`,
   `hält`, `vor`, `auf`, `im`, `am`, `und` …, nicht `an`, das im Englischen Artikel ist),
   so dass Stücke von zwei bis sechs
   Wörtern bleiben; ein Stück über sechs Wörter ohne solches Wort wird gleichmäßig
   geteilt. Stücke ohne ein Wort von mindestens drei Buchstaben, das kein Füllwort ist,
   fallen weg (außer Technik-Angaben).
5. Technik- und Qualitätsangaben (Kamera, Objektiv, Blende, Auflösung, „masterpiece“,
   „best quality“, „highly detailed“, deutsch „Meisterwerk“, „beste Qualität“,
   „fotorealistisch“ und Ähnliches; feste Liste, erweiterbar) werden
   als *nicht prüfbar* markiert und nicht bewertet.
6. Die Alternativen einer Variantengruppe werden für sich kodiert
   (`leaning against {a vintage bicycle|a wrought-iron gate}` → „a vintage bicycle“,
   „a wrought-iron gate“); die Probe zeigt, dass das reicht.

Ergebnis je Prompt-Text: geordnete Liste von Stücken (Phrase, Stelle im Text, Art:
`phrase`, `variant` mit Gruppen-Nummer, `technical`). Bewertet wird der Hauptteil des
Prompts (`core`), ohne Hauptteil der ganze Text.

## 4. Bewertung

Für ein Bild mit Vektor *v* und eine Phrase mit Vektor *t*: z-Wert von *v·t* gegen die
Katalog-Stichprobe (`content_matrix`). Daraus drei Aussagen, jeweils nur wo der Vergleich
sie trägt:

- **Variante gewählt:** In jeder Gruppe gilt die Alternative mit dem höchsten z als
  gezogen, wenn sie die zweitbeste um mindestens 1,0 übertrifft; sonst „unklar“.
- **Deutlich zu sehen:** z ≥ 2,0 gegen den Katalog.
- **Schwächer als bei den Geschwistern:** nur wenn der Prompt-Text mindestens vier
  analysierte Bilder hat (`MIN_GROUP` der Passung). Robuster z-Wert der Phrase unter
  diesen Bildern ≤ −2,0, die Streuung dabei mindestens 0,5 (sonst lassen wenige,
  einander ähnliche Bilder einen winzigen Unterschied groß aussehen; die erste Probe
  ergab ohne diese Grenze Werte bis −6). Varianten zählen hier nicht (eine nicht
  gezogene Alternative ist kein Mangel).

Alle übrigen Phrasen sind *neutral*. Die Oberfläche schreibt nie „fehlt“, sondern
„schwächer als bei N Bildern desselben Prompts“.

Schwellen als Konstanten in `semantic_search/coverage.py` (`CLEAR_Z`, `WEAKER_Z`,
`MIN_PEER_SPREAD`, `VARIANT_MARGIN`); an einem Katalog mit Tornado-Sidecars
nachjustieren.

Gegenprobe mit der Umsetzung (`ki-test`, im Speicher gerechnet): Bild 70 → Gitter und
Hemd gewählt, „slipping off one shoulder“ deutlich, Hose unklar; Bild 35 → Fahrrad und
Hemd gewählt; Bild 96 → „split view composition“, „two side-by-side panels“ und die
Kleidung deutlich, neun Technik-Angaben grau.

## 5. Speicherung und Rechenaufwand

- Neue Tabelle `prompt_phrase_embeddings` (Phrasentext als Schlüssel, normalisiert,
  `model_name`, `HALFVEC(768)`). Phrasen wiederholen sich stark zwischen Prompts, daher je
  Phrase nur ein Vektor. Ohne HNSW-Index: es wird nie über die Phrasen gesucht.
- Eigener Auftrag `phrase_analysis` („Prompt-Phrasen für die Abdeckung“) auf eigener
  Warteschlange, den jede Analyse der Inhaltssuche einreiht, sobald der Katalog Prompts
  hat. Er zeigt Fortschritt und Restzeit, speichert alle 64 Phrasen und pausiert dazwischen,
  solange eine Analyse oder ein Duplikat-Scan wartet oder läuft. Grund: Ein Katalog mit
  60.661 Prompt-Texten hat 443.682 Phrasen; der erste Lauf dauert dort rund acht Stunden
  (etwa 55.000 Phrasen je Stunde) und belegt etwa 890 MB.
- Gefüllt (wie `encode_prompts`, gleiche Regeln zum
  Verwerfen fremder Modelle und nicht mehr gelesener Phrasen), also auch durch
  „Fehlende analysieren“ und `yamm-analyse --clip`.
- Grob 40 bis 70 Phrasen je Prompt; in `ki-test` etwa 4000, nach Entdoppeln weniger.
  Der Text-Encoder schafft das auf der CPU in Sekunden bis wenigen Minuten.
- Die z-Werte werden nicht gespeichert, sondern beim Abruf gerechnet: eine
  Matrixmultiplikation über Stichprobe und Phrasen eines Prompts, Millisekunden.
- Migration `d4f6b8c0e235` (neue Tabelle). Nicht vor dem Release in die echten Kataloge
  einspielen. `--no-embeddings` der Sicherung lässt die Tabelle wie die anderen
  Vektoren aus.

## 6. Oberfläche

### Lightbox (Prompt-Bereich, `PromptPanel`)

- Schalter „🔍 Abdeckung“ neben „Kopieren“. Eingeschaltet wird der Prompt-Text
  eingefärbt: deutlich zu sehen grün, schwächer als bei den Geschwistern bernsteinfarben,
  nicht prüfbar grau, neutral unverändert. Der Schalter bleibt beim Blättern an.
- Darunter eine Legende der vorkommenden Farben und womit verglichen wurde („mit N
  anderen Bildern dieses Prompts und dem Katalog“ oder „mit dem Katalog; ohne
  Hervorhebung heißt nicht, dass es fehlt“).
- Variantengruppen zeigen die gezogene Alternative hervorgehoben, die übrigen
  durchgestrichen; „unklar“ bleibt neutral.
- Tooltip je Stück: z-Wert und, wo vorhanden, Vergleich mit den Geschwistern.
- Fehlen Vektoren, steht dort ein Hinweis mit „Fehlende analysieren“ und „Neu laden“.
  Ohne `clip`-Extra zeigt der Schalter die Meldung des Servers.

### Prompts-Tab (Karte eines Prompt-Textes, `PromptView`)

- Nur für Prompts mit Variantengruppen und Bildern, nur mit Inhaltssuche: „Varianten ▾“
  klappt unter der Karte eine Übersicht auf.
- Je Gruppe eine Zeile („Variante 1“, …): jede Alternative mit der Zahl ihrer Bilder,
  den mittleren Sternen der bewerteten (nicht abgelehnten) und den abgelehnten; dazu
  „N unklar“. Ein Klick auf eine Alternative zeigt ihre Bilder im Katalog („← Zurück zu
  den Prompts“ führt zurück).
- Darunter jedes Bild als Vorschau mit seiner Alternative je Gruppe („–“: unklar) und
  seinen Sternen; abgelehnte blass. Ein Klick zeigt das Bild im Katalog.
- Die Wahl je Bild ist dieselbe wie in der Lightbox (`judge`, Vorsprung ≥ 1,0).
- Nicht analysiert: Hinweis mit „Fehlende analysieren“ und „Neu laden“.
- Probe `ki-test`: Prompt mit 5 Bildern → Fahrrad 1, Gitter 4; Hemd 5; Hose 5 unklar.

### Auswertung (Prompts-Tab, „📊 Auswertung …“, neuer Abschnitt „Abdeckung“)

Katalogweit (`semantic_search/coverage_report.py`):

- **Wirkung einer Phrase** statt des ursprünglich geplanten Anteils „deutlich zu sehen“:
  Der Anteil hätte Motive, die ohnehin jedes Bild zeigt („woman“), als übergangen
  gemeldet. Wirkung = mittlere Ähnlichkeit der Bilder, deren Prompt die Phrase hat,
  minus die der übrigen analysierten Bilder mit Prompt, geteilt durch die
  Standardabweichung über alle. Beurteilt werden Phrasen (nicht Varianten, nicht
  Technik) aus mindestens drei Prompt-Texten mit je mindestens fünf Bildern mit und ohne.
- **Ohne sichtbare Wirkung** (unter +0,5, schwächste zuerst) und **Deutlichste
  Wirkung** (stärkste zuerst), je bis 30. Ein Klick sucht die Phrase im Prompt.
  Der Dialog sagt dazu: ein Zusammenhang, keine Ursache (Phrasen derselben Vorlage
  kommen zusammen vor).
- Probe `ki-test`: ohne Wirkung „fine details“, „depth of field“, „realism“, „cinematic
  color grading“, „cinemascope“, „professional lighting“, „dslr“, „sharp focus“;
  deutlich „in a sun-dappled meadow“ (+2,2), „emerald foliage into painterly bokeh“.
- **Varianten und Bewertung:** die Alternativen aller Prompts (nach Phrase
  zusammengefasst, gewählt wie auf der Prompt-Karte) mit Bildern, mittleren Sternen,
  Anteil guter und abgelehnter, als Tabelle wie die Generator-Statistik (bis 100, die
  häufigsten zuerst). Ein Klick zeigt ihre Bilder (bis 1000); darunter, wie oft die
  Variante eines Bildes unklar ist. Braucht Bewertungen, um etwas zu sagen.

## 7. API

- `GET /api/search/prompt-coverage/{image_id}`: Stücke des Prompts in Reihenfolge, je
  Stück Art, z-Wert, Aussage und gegebenenfalls Gruppe und gewählte Alternative;
  `analysed: false`, solange Vektoren fehlen. 503 ohne `clip`-Extra, 404 ohne Prompt.
- `GET /api/search/prompt-variants?hash=<effective_hash>`: die Gruppen mit ihren
  Alternativen und je vorhandenem Bild (Pfad, Sterne, abgelehnt) die gezeigte
  Alternative je Gruppe; 404 bei unbekanntem Text, 503 ohne `clip`-Extra.
- `GET /api/search/prompt-coverage`: katalogweite Auswertung (Wirkung der Phrasen,
  Varianten mit Bewertung; 503 ohne `clip`-Extra).

## 8. Tests

- Unit (ohne Datenbank): `coverage_phrases` mit Variantengruppen, `::`, `BREAK`, LoRAs,
  Gewichten, langen Sätzen, Technik-Angaben; die Auswahl der Variante und die Schwellen
  mit festen Vektoren.
- Integration: mit `FakeEncoder` (Farbkanäle) ein Prompt `{red|blue} …` mit roten und
  blauen Bildern; gezogene Variante, „deutlich zu sehen“, der Vergleich mit Geschwistern
  und `analysed: false`.

## 9. Einordnung: in die Prompts-Seite integrieren?

Ja, aber nicht als eigener Tab und nicht nur auf der Prompts-Seite.

- **Pro Bild gehört es in die Lightbox.** Dort steht der Prompt schon (`PromptPanel`),
  dort schaut man sich ein einzelnes Bild an. Ein eigener Tab müsste Bild und Prompt
  noch einmal zeigen.
- **Die Varianten gehören auf die Prompt-Karte im Prompts-Tab.** Sie betreffen alle
  Bilder eines Prompt-Textes, und genau das zeigt die Karte schon. Das ist der Teil mit
  dem meisten Nutzen: die Probe trennt die Varianten sicher, und bisher weiß YAMM nicht,
  welches Bild welche Variante zeigt.
- **Katalogweites gehört in die vorhandene Auswertung.** Ein vierter Abschnitt
  „Abdeckung“ neben Generator, Phrasen und Passung, gleiche Bedienung.
- **Die Passung bleibt.** Sie ist billig und findet grobe Ausreißer. Die Abdeckung
  erklärt sie: aus der Passungsliste führt ein Klick in die Lightbox mit eingeschalteter
  Abdeckung.

Nutzen und Grenzen:

- Großer Nutzen bei Prompts mit Varianten (Viertel der Texte in `ki-test`) und bei
  langen Prompts, deren hinterer Teil der Passung entgeht.
- Mäßig für Einzelphrasen: „deutlich zu sehen“ ist belastbar, „fehlt“ nur im Vergleich.
  In einem Katalog mit gleichförmigen Motiven bleibt vieles neutral. Die Oberfläche muss
  das ehrlich zeigen, sonst wirkt das Werkzeug falsch.
- SigLIP erkennt Gegenstände, Kleidung, Orte und Bildaufbau gut, Zahlen, Alter,
  Licht-Feinheiten und Stile schlechter. Das gehört in die Hilfe.

Vorschlag für die Reihenfolge:

1. `coverage_phrases`, Tabelle und Kodieren in der Analyse, API je Bild, Lightbox.
2. Varianten auf der Prompt-Karte.
3. Abschnitt „Abdeckung“ in der Auswertung (übergangene Phrasen, Varianten gegen
   Bewertung). Lohnt sich erst mit Bewertungen.

## 10. Ehemals offene Punkte (umgesetzt 2026-12-18)

### 10a. Weitere Schreibweisen

Siehe Abschnitt 3, Schritt 1. In den echten Katalogen kam am 2026-12-18 nur `{a|b}` vor
(37 von 117 Prompts in `ki-test`); die übrigen Schreibweisen sind an Beispielen getestet.
Midjourney-Permutationen `{a, b}` werden nicht erkannt: Midjourney löst sie vor dem
Erzeugen auf, die Metadaten eines Bildes enthalten schon die gezogene Fassung, und mit
Komma kollidiert die Schreibweise mit der Betonung `{…}` von NovelAI.

### 10b. Passung je Variante

Die Passung (`specs/prompt-auswertung.md`) vergleicht ein Bild, dessen Prompt
Variantengruppen hat, nicht mehr mit der Vorlage, sondern mit dem Text, aus dem es am
wahrscheinlichsten entstand: jede Gruppe durch die Alternative ersetzt, die das Bild zeigt
(Wahl wie auf der Prompt-Karte, Vorsprung ≥ 1,0), eine Gruppe ohne klare Wahl weggelassen
(`realise` in `prompt_manager/coverage.py`). Gruppen, die mehrere Alternativen ziehen,
bleiben wie geschrieben.

- `semantic_search/variant_fit.py`: `variant_images` bestimmt die Texte,
  `encode_variant_texts` kodiert sie im Auftrag `phrase_analysis` nach den Phrasen
  (die Wahl braucht deren Vektoren; eigene Zählung, Restzeit und Pausen wie dort),
  `variant_fits` liefert der Passung je Bild die
  Ähnlichkeit mit seinem Text. Ein noch nicht kodierter Text lässt die Passung der
  Vorlage stehen.
- Tabelle `prompt_variant_embeddings` (SHA-256 des Textes als Schlüssel, `model_name`,
  `HALFVEC(768)`, ohne Index), Migration `e5a7c9d1f346`. Bilder mit derselben Wahl teilen
  sich einen Vektor; Texte, die kein Bild mehr zeigt, verwirft die nächste Analyse. Die
  Stichprobe des Katalogs ist stabil (`baseline_vectors`), die Wahl springt also nicht
  zwischen zwei Läufen.
- Probe `ki-test` (im Speicher, SigLIP 2): 37 Bilder mit Varianten, 31 verschiedene
  Texte. Bild 70 fällt nicht mehr auf (z −4,7 → −0,7), es zeigt Gitter und Hemd wie
  gezogen. Bilder mit vielen Gruppen passen deutlich besser (Bild 89, 14 Gruppen:
  Ähnlichkeit 0,06 → 0,20), weil die Vorlage mit allen Alternativen weit über die 64
  Token reicht, die SigLIP liest. Auffällig blieb danach ein Bild statt zwei.

### 10c. Deutsche Prompts

SigLIP 2 ist mehrsprachig. Bindewörter, Füllwörter und Technik-Angaben haben jetzt
deutsche Einträge (Abschnitt 3, Schritte 4 und 5). In den Katalogen gab es am 2026-12-18
keine deutschen Prompts; getestet an einem Beispiel.

## 11. Offene Punkte

- Die Bindewort-Listen kennen Englisch und Deutsch, keine weiteren Sprachen.
- Verschachtelte Gruppen werden weiter nur in ihrer innersten Ebene erkannt.
