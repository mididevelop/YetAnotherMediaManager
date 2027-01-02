# Bildmodell auf der Grafikkarte

Stand 2027-01-02. Umgesetzt. Wunsch: Titel, Beschreibungen, Tag-Vorschläge, Themennamen und
Prompt-Konvertierung sollen nicht mehr über eine Minute je Bild auf der CPU brauchen.

## 1. Messung

RX 5500 XT (8 GB), llama.cpp b13895 (Vulkan, Windows), `Huihui-Qwen3.5-2B-abliterated` als
GGUF Q8_0 mit Bildteil in f16; Bilder mit 448 px, YAMMs eigene Frage:

| | CPU (transformers, `bfloat16`, 6 Threads) | GPU (llama.cpp) |
|---|---|---|
| Beschreibung eines Bildes | 68–73 s | 1,3–2,3 s |
| Tokens je Sekunde | 0,9 | 77 |
| erste Anfrage (Modell laden) | 16 s zusätzlich | 5–6 s zusätzlich |

Die Texte sind ähnlich gut; Aufschriften im Bild liest das Modell auf beiden Wegen nicht
verlässlich. Belegt werden gut 3 GB Grafikspeicher.

## 2. Aufteilung

- Nur die Modellaufrufe wandern (`generate`: Text, Bild, Länge, Ziehen). Fragen, Auswerten,
  SigLIP-Auswahl und Speichern bleiben in YAMM.
- **Agent** (`upscaler/llama.py`, `POST /chat`): startet `llama-server` bei der ersten Frage
  auf einem freien Port von localhost (mit Zufallsschlüssel) und beendet ihn nach `LlamaIdle`
  Sekunden ohne Frage. Unter Windows hängt er an einem Job-Objekt und endet mit dem Agenten,
  auch wenn dieser hart beendet wird.
- **YAMM** (`captioner/agent.py`, `AgentCaptioner`): fragt den Agenten aus `<Upscaler>
  AgentUrl`; `<Captions> Backend local` schaltet das ab.

## 3. Eine Grafikkarte für alles

Fragen, Bilder und Videos teilen sich eine Sperre. Vor Upscayl und Video2X wird das Modell
entladen, der Grafikspeicher gehört dann ihnen. Eine Frage wartet höchstens 30 s auf die
Karte, danach lehnt der Agent ab (ein Video kann Stunden dauern).

## 4. Rückfall auf die CPU

Ist der Agent aus, zu alt, beschäftigt oder scheitert llama.cpp, rechnet YAMM auf der CPU
weiter und fragt den Agenten frühestens nach 60 s wieder. Das CPU-Modell wird erst dann
geladen. Hat der Agent ein **anderes Modell** (`<Captions> Model` auf beiden Seiten), nutzt
YAMM ihn nicht: die Texte sollen nicht stillschweigend von einem anderen Modell stammen. Die
Statusseite nennt den Grund.

Der Agent liefert nur, was gefragt wird; er sieht weder Ordner noch Datenbank. Bilder gehen
verkleinert (`ImageSize`) als PNG zu ihm und werden dort nicht gespeichert.
