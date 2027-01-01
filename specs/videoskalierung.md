# Videos hochskalieren (Video2X)

Stand 2026-12-15 (YAMM 0.85.2). Wunsch: Kleine Videos in Digital-Art-Katalogen
(Animationen, Clips mit 640×360 oder weniger) mit KI auf bis zu 1280 Pixel an der langen
Seite bringen, wie Bilder mit Upscayl. Videos vom Smartphone oder von der DSLR werden
nicht hochskaliert.

## 1. Ausgangslage

- Bilder werden über `yamm-upscale-agent` hochskaliert (`apps/upscaler/agent.py`): Er
  läuft dort, wo die GPU ist, und nimmt das Bild per HTTP an. Der YAMM-Container kann die
  Windows-Binaries nicht starten und erreicht die GPU nicht.
- Videos lehnt das Hochskalieren heute ab (`upscale_api.py`, `_upscale_inputs`).
- Im Katalog zeigt ein hochskaliertes Bild auf das Ergebnis `<stem>_x<n><suffix>` neben
  dem Original. Das Original merkt es sich in `original_path/_width/_height`, es lässt sich
  zurückholen (`upscaled.py`). Die Ergebnisse stehen in `upscale_results`.
- **Video2X 6.4.0** ist auf dem Windows-PC installiert (`C:\Program Files\Video2X Qt6`).
  Neben der Qt-Oberfläche gibt es die Kommandozeile `video2x.exe`. Sie arbeitet mit
  Vulkan/ncnn (kein PyTorch/ROCm), findet die RX 5500 XT als Gerät 0 und läuft auch aus
  WSL. Sie bringt Real-ESRGAN, Real-CUGAN, libplacebo (Anime4K) und RIFE mit, kopiert
  Ton- und Untertitelspuren und kodiert mit libx264.

**Gemessen** (640×360, 25 fps, sehr detailreicher Inhalt, `-b` ohne Kodieren):

| Verfahren | fps | 1 min Video |
|---|---|---|
| libplacebo `anime4k-v4-a` → 1920×1080 | 41 | ≈ 40 s |
| Real-ESRGAN `realesr-animevideov3` ×2 | 11 | ≈ 2,5 min |
| Real-CUGAN ×2 | 11 | ≈ 2,5 min |
| Real-ESRGAN `realesrgan-plus` ×4 | 0,4 | ≈ 1 h |

## 2. Wo es angeboten wird

- Neue Funktion `Feature.VIDEO_UPSCALE` in `shared/catalog_profile.py`. Sie gehört zu
  den Typen `digital_art` und (seit 2026-12-29) `generative`.
- Ohne die Funktion: Der Endpunkt antwortet 403 (`require_feature`), die Oberfläche
  zeigt den Knopf nicht an. Videos aus Fotografie-Katalogen werden so nie
  hochskaliert.
- `mixed` hat alle Funktionen außer `VIDEO_UPSCALE` (`frozenset(Feature) - {…}`):
  In einem gemischten Katalog können Videos vom Smartphone oder von der Kamera liegen.

## 3. Zielgröße

Die lange Seite wird auf höchstens **1280** gebracht, das Seitenverhältnis bleibt. Der KI-Faktor
ist 2 oder 4. YAMM wählt den kleinsten Faktor, der 1280 erreicht. Wird 1280 dabei
überschritten, verkleinert YAMM das Ergebnis danach genau auf das Ziel.

```
lang   = max(Breite, Höhe)
faktor = 2, wenn lang * 2 >= 1280, sonst 4
ziel   = min(1280, lang * faktor)                  # lange Seite des Ergebnisses
kurz   = gerade(round(kurze_Seite * ziel / lang))  # H.264 braucht gerade Maße
```

| Quelle | Faktor | Video2X liefert | Ergebnis |
|---|---|---|---|
| 640 × 360 | 2 | 1280 × 720 | 1280 × 720 (keine Verkleinerung) |
| 500 × 281 | 4 | 2000 × 1124 | 1280 × 720 (281 · 1280/500 = 719,4 → 720) |
| 854 × 480 | 2 | 1708 × 960 | 1280 × 720 |
| 360 × 640 (Hochformat) | 2 | 720 × 1280 | 720 × 1280 |
| 300 × 200 | 4 | 1200 × 800 | 1200 × 800 (Faktor 4 ist die Grenze) |
| 1280 × 720 und größer | – | – | wird nicht angeboten bzw. übersprungen |

- Die Rechnung steht als reine Funktion ohne Datenbank in `apps/upscaler/video.py`
  (`video_target(width, height) -> VideoTarget(factor, width, height) | None`), mit
  Tests für die Tabelle oben. Die Auswahlleiste rechnet die Vorschau mit derselben Regel
  (`frontend/src/videoTarget.ts`).
- Die Breite oder Höhe kommt aus `catalog_images.width/height` (vom Import, nach der
  Drehung im Container). Fehlt sie, liest der Job sie mit `probe`.
- Die Grenze ist `<Upscaler> VideoMaxSide` (Standard 1280).
- Nachtrag 0.112: Wahlweise **640** an der langen Seite (Knopf „auf 640“ neben
  „⤢ Auf 1280 hochskalieren“, `max_side` der Anfrage, angeboten in `sides` der Optionen).
  Sehr kleine Videos (310 × 174) zeigen bei 1280 zu viele KI-Fehler. Dieselbe Regel:
  310 × 174 → ×4 (1240 × 696) → 640 × 360. Die Datei heißt `<stem>_x<faktor>_640.mp4`,
  damit sie nicht mit dem 1280er Ergebnis zusammenfällt.

## 4. Ablauf

1. Sind im Katalog nur Videos ausgewählt, bietet die Auswahlleiste (unter „Dateien ▾“)
   „⤢ Auf 1280 hochskalieren“ an. Der Tooltip nennt für jedes Video, was daraus wird.
   Videos mit langer Seite ≥ 1280 werden übersprungen und gezählt.
2. Der Job (Warteschlange „Hochskalieren“, eigene Job-Art `video_upscale`, die GPU
   arbeitet ein Video nach dem anderen) lädt das Video zum Agenten hoch.
   Hat es umsortierte Frames (B-Frames, bei MP4 üblich), schickt YAMM stattdessen eine
   fast verlustfreie Kopie ohne sie (`without_reordering`, H.264 CRF 6, Matroska, Ton
   kopiert): Video2X 6.4 leert den Decoder am Dateiende nicht und verlöre sonst die
   letzten ein bis zwei Frames (gemessen 2027-01-01). Lässt sich die Kopie nicht
   schreiben, geht das Original hin.
3. Der Agent ruft auf:
   `video2x.exe -i <in> -o <out.mkv> -p realesrgan --realesrgan-model realesr-animevideov3 -s <faktor> -d <gpu> -c libx264 -e crf=12 -e preset=veryfast`
   Das Zwischenergebnis ist fast verlustfrei kodiert (CRF 12), damit die zweite
   Kodierung kaum etwas kostet. Als Erfolg zählt: Die Datei existiert und Video2X hat
   „processed successfully“ gemeldet. Aus WSL heraus endet `video2x.exe` auch nach einem
   erfolgreichen Lauf mit dem Exit-Code 9, bei einem Fehler mit 1.
4. YAMM holt das Ergebnis ab und kodiert es mit PyAV (`shared/video.py`) in die
   Zielgröße (Lanczos, falls verkleinert werden muss): H.264 CRF 18, `yuv420p`, Ton AAC,
   MP4 (`encode_scaled`). Das Ergebnis spielt jeder Browser
   ab (`video_playback = native`).
5. Die Datei `<stem>_x<faktor>.mp4` liegt neben dem Original (mit Dateischutz in
   `<Upscaler> OutputDir`). Der Katalogeintrag zeigt darauf und behält das Original in
   `original_*`, wie bei Bildern (`upscaled.py`): Zurückholen, erneut Hochskalieren
   (startet vom Original) und „Original mit löschen“ funktionieren gleich. Das
   Vorschaubild wird neu erzeugt, Länge und Größe werden neu gelesen.
6. Tags, Bewertung, Texte, Serie, Alben bleiben, denn die Id ändert sich nicht. Die
   Embeddings hängen am Pfad. Die Analyse nach dem Import rechnet sie für das neue
   Vorschaubild neu.

## 5. Agent

Ein einzelner HTTP-Aufruf reicht nicht, weil ein Video Minuten bis Stunden braucht.
Deshalb bekommt der Agent eine kleine Job-Schnittstelle:

| Aufruf | Wirkung |
|---|---|
| `POST /videos?name=…&factor=2\|4` (Rumpf: Video) | Speichert das Video und reiht es ein. Antwort: `{"id", "state", …}` |
| `GET /videos/{id}` | `{"state": queued\|running\|done\|failed, "fraction", "error"}` |
| `GET /videos/{id}/file` | Das Ergebnis (bei `done`) |
| `DELETE /videos/{id}` | Bricht ab oder räumt auf, beendet `video2x.exe` |

- Der Fortschritt kommt aus der Ausgabe von Video2X (verarbeitete Frames / Gesamtzahl).
  Lässt er sich nicht lesen, bleibt `fraction` bei 0 und die Jobübersicht zeigt „läuft“.
- Bilder und Videos teilen sich ein Schloss: Es arbeitet immer nur ein Prozess auf der GPU.
- YAMM fragt alle 2 s nach dem Stand. Bleibt eine Antwort aus (Docker Desktops Weg zum
  Windows-Host setzt ab und zu eine Minute aus), fragt es weiter; erst nach 5 Minuten ohne
  Antwort gilt das Video als fehlgeschlagen und die Aufgabe des Agenten wird abgebrochen.
- Den Arbeitsordner löscht der Agent nach dem Abholen oder Abbrechen, nicht abgeholte
  Ergebnisse spätestens nach 24 h.
- `GET /health` meldet zusätzlich `video: {available, reason, models}`.
- Neue Konfiguration auf der Agentenseite: `<Upscaler> Video2xBinary` (z. B.
  `C:\Program Files\Video2X Qt6\video2x.exe`), `VideoModel` (Standard
  `realesr-animevideov3`). `GpuId` gilt für beide.
- Ein Upload darf höchstens `MAX_VIDEO_UPLOAD` = 4 GiB groß sein.

## 6. Oberfläche

- Statt Modell und Faktor zeigt die Auswahlleiste bei reinen Video-Auswahlen den Knopf
  „⤢ Auf 1280 hochskalieren“. Sein Tooltip enthält die Vorschau je Video
  („640 × 360 → 1280 × 720 (KI ×2)“). Das Modell kommt aus der Agent-Konfiguration.
- Ist der Agent nicht erreichbar oder fehlt Video2X, ist der Knopf gesperrt und der
  Tooltip nennt den Grund (aus `/health`).
- Neben dem Knopf steht der Fortschritt („Video 1/2 · KI 45 %“), danach das Ergebnis. Die
  Kacheln zeigen dann die neue Datei.
- Jobübersicht (⟳): Job-Art „Videos hochskalieren“ mit Fortschritt, Abbrechen beendet
  auch Video2X auf dem Agenten.
- Lightbox und Infopanel zeigen wie bei Bildern „hochskaliert ×2, Original zurückholen“.

## 7. Datenmodell

Keine Migration. `upscale_results` (`model`, `scale`) und `catalog_images.original_*`
reichen aus. In `model` steht `video2x:realesr-animevideov3`.

## 8. Tests

- `video_target`: die Tabelle aus Abschnitt 3, gerade Maße, `None` ab 1280.
- Agent mit einem Fake-`video2x` (Skript, das die Eingabe kopiert und Fortschritt
  schreibt): Einreihen, Fortschritt, Abholen, Abbrechen, Aufräumen, Token.
- Job in YAMM mit einem Fake-Agenten: Verkleinern auf das Ziel (500×281 → 1280×720),
  Ton bleibt, `original_*` gesetzt, Zurückholen, Dateischutz → OutputDir, 403 in einem
  Foto-Katalog.
- E2E: Ein Video in einem Digital-Art-Katalog zeigt den Abschnitt im Dialog, in einem
  Foto-Katalog nicht.

## 9. Entscheidungen (2026-12-15)

1. **Nur „Digital Art“:** Auch „Gemischt“ bekommt die Funktion nicht, weil dort Videos
   vom Smartphone oder von der Kamera liegen können. Geändert am 2026-12-29: „KI-Bilder“
   hat sie auch; ein hochskaliertes Video behält seinen Prompt.
2. **Nur `realesr-animevideov3`:** Es gibt im Dialog keine Modellwahl. Das Modell lässt
   sich nur über `<Upscaler> VideoModel` ändern.
3. **RIFE (Bildrate verdoppeln) wird nicht eingebaut** (getestet 2026-12-15): Ein
   gezeichneter 2D-Clip (30 fps, 69 % wiederholte Frames) wurde mit `rife-v4.26` auf
   60 fps sichtbar schlechter (Artefakte, die Ruhephasen bleiben nicht ruhig). Ein
   3D-Rendering (24 → 48 fps) lief danach okay, aber nicht so viel besser, dass es eine
   Funktion lohnt. Ein Drittel der Videos hat ohnehin schon 60 fps.

## 10. Animierte GIFs (2026-12-19)

Wunsch: Animierte GIFs (oft klein, z. B. 320 × 240) hochskalieren. Bisher landeten sie
beim Bild-Hochskalieren (Upscayl), das nur das erste Frame liest und ein stehendes PNG
schreibt.

- **Weg:** Wie Videos über Video2X (`realesr-animevideov3`), gleiche Zielgröße
  (Abschnitt 3; ×4 ist die Grenze, 101 × 60 → 404 × 240), gleiche Job-Art
  `video_upscale`, gleiche Funktion `Feature.VIDEO_UPSCALE` („KI-Bilder“ und „Digital Art“).
- **Hin:** YAMM schreibt die Frames des GIFs (von Pillow mit Disposal zusammengesetzt)
  als verlustfreies Video (FFV1, `bgr0`, Matroska, ein Videoframe je GIF-Frame, feste
  Rate; ungerade Maße erlaubt). Der Agent bekommt es wie jedes Video, er braucht keine
  Änderung.
- **Zurück:** `encode_webp` (`shared/animation.py`) liest das Ergebnis, skaliert auf das
  Ziel (Lanczos) und schreibt ein **animiertes WebP** (`libwebp_anim` über PyAV, Qualität
  90):
  - Jedes Frame behält seine Anzeigedauer aus dem GIF (unter 20 ms oder ohne Angabe:
    100 ms, wie Browser GIFs zeigen). Die Dauer des letzten Frames schätzt FFmpeg; YAMM
    trägt sie danach im letzten `ANMF`-Chunk ein (gleiche Frames, die libwebp
    zusammenlegt, bleiben in der Summe richtig).
  - Transparenz: Video2X kennt keinen Alphakanal; er kommt aus dem GIF-Frame, mit
    Lanczos auf das Ziel skaliert (weiche Kanten).
  - Schleife: ohne NETSCAPE-Angabe einmal, `0` endlos, `n` → `n + 1` Durchläufe.
  - Liefert Video2X eine andere Frame-Zahl, wird die Gesamtdauer gleichmäßig verteilt.
- **Ergebnis:** `<stem>_x<faktor>.webp` neben dem GIF (Dateischutz: `OutputDir`); der
  Katalogeintrag bleibt ein Bild und zeigt darauf, das GIF bleibt als Original
  (zurückholbar).
- **Warum WebP:** GIF hätte nur 256 Farben (die weichen KI-Übergänge wären weg) und
  würde bei ×4 sehr groß; MP4 verlöre Transparenz und Schleife.
- **Auswahl:** Die Oberfläche bietet den Video-Knopf, wenn nur Videos und GIFs gewählt
  sind (`upscalesAsVideo`: Endung `.gif`, auch beim Original eines schon hochskalierten
  Eintrags). Ob ein GIF animiert ist, entscheidet der Server: Stehende GIFs lehnt
  `/api/upscale/videos` ab (422), animierte lehnt `/api/upscale` ab (422).
