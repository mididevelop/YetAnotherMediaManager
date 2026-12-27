# YAMM auf Debian 13 (trixie) installieren

Diese Anleitung richtet YAMM auf einem zweiten Rechner mit Debian 13 ein: PostgreSQL
und YAMM laufen als Docker-Container, auf dem Rechner selbst liegen nur das
Projekt (Quellcode, Konfiguration, `var/`) und `uv` für die Kommandozeilen-Werkzeuge
(Sicherung, Wiederherstellung, Version). Node.js wird nicht gebraucht: das Frontend
baut das Docker-Image selbst.

```
Debian 13
├── Docker: yamm-postgres  (PostgreSQL 18 + pgvector, Daten im Docker-Volume)
├── Docker: yamm           (Web-Oberfläche auf Port 8001)
└── ~/projects/YetAnotherMediaManager
    ├── config/yamm.json   (Konfiguration)
    ├── var/               (Vorschaubilder, Sicherungen, Papierkorb, Logs)
    └── .env, docker-compose.override.yml   (rechnerspezifisch, nicht in git)
```

Optional, am Ende beschrieben: Zugriff aus dem Heimnetz, einen bestehenden Katalog
übernehmen, Hochskalieren mit Upscayl.

Zeitbedarf: etwa 30 Minuten, davon 10–15 Minuten für den ersten Image-Build (das
Image ist rund 1,7 GB groß, es enthält PyTorch für die Duplikatsuche).

---

## 1. Voraussetzungen

* Debian 13, ein Benutzer mit `sudo`-Rechten (im Folgenden der eigene Benutzer, nicht
  `root`).
* Etwa 5 GB freier Platz für Images und Datenbank, dazu Platz für Vorschaubilder
  (rund 10–20 KB pro Bild) und Sicherungen.
* Zugang zum privaten GitHub-Repository `mididevelop/YetAnotherMediaManager`
  (SSH-Schlüssel, siehe Schritt 3).
* Die Bilder auf diesem Rechner (lokale Platte, USB-Platte oder Netzlaufwerk).

## 2. Docker installieren

Docker aus dem offiziellen Docker-Repository (das Debian-Paket `docker.io` hat kein
`docker compose` in der benötigten Version):

```bash
sudo apt update
sudo apt install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources > /dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: $(. /etc/os-release && echo "$VERSION_CODENAME")
Components: stable
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Den eigenen Benutzer in die Gruppe `docker` aufnehmen, damit `docker` ohne `sudo`
läuft, dann **ab- und wieder anmelden** (oder neu starten):

```bash
sudo usermod -aG docker "$USER"
```

Prüfen (nach dem erneuten Anmelden):

```bash
docker run --rm hello-world
docker compose version
```

Docker startet beim Hochfahren automatisch (`systemctl is-enabled docker` zeigt
`enabled`); die YAMM-Container starten dann von selbst mit.

## 3. uv installieren und das Projekt holen

`uv` verwaltet Python (3.15 lädt es selbst herunter) und die Kommandozeilen-Werkzeuge
von YAMM:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.bashrc          # oder neues Terminal: ~/.local/bin muss im PATH sein
uv --version
```

Klonen (der Ort ist frei wählbar; die Anleitung nimmt `~/projects`):

```bash
mkdir -p ~/projects && cd ~/projects
git clone https://github.com/mididevelop/YetAnotherMediaManager.git
cd YetAnotherMediaManager
uv sync                   # Python 3.15 + Abhängigkeiten für die Werkzeuge
uv run yamm-version       # z. B. 0.2.1.dev5+g0be4c94d6
```

> Alle weiteren Befehle laufen **im Projektordner**.

## 4. Konfigurieren

Die Vorlagen in `setup/` enthalten keine Pfade eines bestimmten Rechners, nur
`${HOME}`. `yamm-setup` erzeugt daraus die drei Dateien dieses Rechners und legt
`var/` und `darktable/` an (fehlende Ordner würde Docker sonst als `root` anlegen):

```bash
uv run yamm-setup linux
```

```
written: config/yamm.json
written: .env
written: docker-compose.override.yml
```

Am Ende nennt es fehlende Ordner, z. B. `mounted folder /home/<user>/Bilder does not
exist` – dann den Ordner anlegen oder die Pfade anpassen (unten). Vorhandene Dateien
lässt es stehen; `--force` ersetzt sie und hebt die alten als `*.bak` auf.

### 4.1 `.env` (Docker-Einstellungen dieses Rechners)

`YAMM_UID`/`YAMM_GID` hat `yamm-setup` schon auf den eigenen Benutzer gesetzt. Ein
eigenes Datenbank-Passwort: `POSTGRES_PASSWORD` ändern und dasselbe Passwort in
`config/yamm.json` unter `Database` → `Url` eintragen. Die Datenbank ist nur auf
diesem Rechner erreichbar (`127.0.0.1`); `POSTGRES_BIND=0.0.0.0` öffnet sie fürs Netz –
dann unbedingt vorher ein eigenes Passwort setzen.

### 4.2 `config/yamm.json`

Die Werte enthalten weiter `${HOME}`; YAMM setzt beim Start den Heimordner ein (auf
dem Rechner wie im Container). Anzupassen:

* **`Media` → `Root`**: die Ordner mit den Bildern (Vorgabe `${HOME}/Bilder`); nur
  darunter zeigt der Tab „Ordner“ etwas an und nur von dort lassen sich Ordner in den
  Katalog aufnehmen.
* **`Database` → `Url`**: Benutzer und Passwort wie in `.env`. `localhost` stimmt –
  im Container ersetzt `docker-compose.yml` den Host durch `postgres`.
* **`Upscaler`**: vorbereitet für Upscayl als `.deb` in `/opt/Upscayl`; ohne
  Hochskalieren kann es so bleiben (Abschnitt 8).
* **`Darktable`**: nur für den einmaligen Import aus Darktable
  (`${HOME}/.config/darktable/`). Stammt die Datenbank von einem anderen Rechner, auf
  dem die Bilder woanders lagen, ordnet `PathMap` die alten Ordner den neuen zu, z. B.
  `"PathMap": {"D:\\bilder\\import": "/daten"}` (im JSON jeder `\`
  doppelt). `uv run yamm-darktable-info` zeigt vor dem Import, ob alle Ordner gefunden
  werden.

Variablen lassen sich auch mit Vorgabe schreiben, z. B.
`"${BILDER:-${HOME}/Bilder}"`; eine nicht gesetzte Variable ohne Vorgabe meldet YAMM
beim Start mit dem betroffenen Eintrag.

### 4.3 `docker-compose.override.yml` (Bilderordner)

Der Katalog speichert **absolute Pfade**. Der Container muss die Bilder deshalb unter
**denselben Pfaden** sehen wie der Rechner. Die Vorlage bindet `${HOME}/Bilder` ein:

```yaml
services:
  yamm:
    extra_hosts:
      - "host.docker.internal:host-gateway"
    volumes:
      - ${HOME}/Bilder:${HOME}/Bilder
```

Jeder Ordner aus `Media` → `Root` gehört hierher (z. B. `- /srv/bilder:/srv/bilder`),
außerdem ein Sicherungsordner außerhalb von `var/`, falls einer gewählt wird.
`extra_hosts` braucht nur das Hochskalieren (Abschnitt 8), stört aber sonst nicht.

## 5. Image holen oder bauen und starten

Das YAMM-Image gibt es auf zwei Wegen. **Holen** ist der schnellere, gerade auf
schwächeren Rechnern (ein Notebook braucht für den Bau 20–30 Minuten).

### 5a. Fertiges Image aus der GitHub Container Registry (empfohlen)

GitHub baut das Image bei jedem Release (`v0.2.1` …) und legt es als öffentliches Paket
`ghcr.io/mididevelop/yamm` ab; zum Herunterladen ist keine Anmeldung nötig.

1. In `.env` das Image eintragen:

   ```
   YAMM_IMAGE=ghcr.io/mididevelop/yamm:latest
   ```

2. Holen und starten – wie alle `docker compose`-Befehle **im Projektordner**, denn dort
   liegen `docker-compose.yml`, `.env` und `docker-compose.override.yml`:

   ```bash
   cd ~/projects/YetAnotherMediaManager
   docker compose --profile app pull yamm
   docker compose --profile app up -d
   docker compose logs -f yamm        # Strg+C beendet nur die Anzeige
   ```

`:latest` ist immer das neueste Release; eine feste Version geht auch, z. B.
`ghcr.io/mididevelop/yamm:0.2`.

### 5b. Selbst bauen

```bash
YAMM_VERSION=$(uv run yamm-version) docker compose --profile app build   # 10–15 min, Notebook länger
docker compose --profile app up -d
docker compose logs -f yamm        # Strg+C beendet nur die Anzeige
```

(Ohne `YAMM_IMAGE` in `.env` heißt das Image `yamm:latest`.)

### Prüfen

Beim Start legt YAMM die Datenbank-Tabellen an (`yamm-initdb`). Fertig ist es, wenn
im Log `Uvicorn running on http://0.0.0.0:8001` steht. Prüfen:

```bash
docker ps --format '{{.Names}} {{.Status}}'      # yamm und yamm-postgres: (healthy)
curl -s http://127.0.0.1:8001/api/health
```

Dann im Browser auf diesem Rechner **http://127.0.0.1:8001** öffnen. Neben „YAMM“
steht die Version.

Bequemer geht es mit der Bash-Ergänzung: einmal in `~/.bashrc` eintragen

```bash
echo 'source ~/projects/YetAnotherMediaManager/scripts/yamm-completion.bash' >> ~/.bashrc
```

Danach ergänzt die Tab-Taste die `yamm-*`-Befehle, und `yamm` kürzt die Docker-Befehle
ab, von jedem Ordner aus: `yamm update` (git pull, Image holen, neu starten),
`yamm logs -f`, `yamm status`, `yamm exec yamm-backup --all`, `yamm psql`;
`yamm help` zeigt alle.

### Erste Schritte in der Oberfläche

1. Tab **Ordner**: einen Bilderordner wählen, **„In Katalog aufnehmen“**.
2. Tab **Katalog**: die Bilder erscheinen; Vorschaubilder entstehen beim Blättern
   oder gesammelt über **⚙ → „Prüfen & Vorschaubilder“**.
3. **⚙ → „Datenbank-Sicherung …“**: Zielordner und Zeitplan kontrollieren
   (Vorgabe: täglich nach `var/backups`).

## 6. Zugriff aus dem Heimnetz (optional)

Ohne weitere Einstellung antwortet YAMM nur auf diesem Rechner. Für Handy, Tablet
oder andere Rechner:

1. **Passwort setzen** – YAMM hat keine Benutzerkonten; ohne Passwort könnte jedes
   Gerät im Netz Bilder bearbeiten und löschen. In `config/yamm.json`:

   ```json
   "ThumbnailViewer": { "Port": 8001, "TrashDir": "var/trash", "User": "yamm", "Password": "…" }
   ```

2. **Port öffnen** – in `.env`:

   ```
   YAMM_BIND=0.0.0.0
   ```

3. Übernehmen: `docker compose --profile app up -d`

Aufruf dann mit der Adresse des Rechners, z. B. `http://192.168.178.40:8001`
(`hostname -I` zeigt sie). Der Browser fragt einmal nach Benutzer und Passwort. Ohne
HTTPS geht das Passwort unverschlüsselt durchs Netz – es hält Gäste im Heimnetz
fern, aber keinen, der den Netzverkehr mitschneidet. Debian hat ohne eigene
Einrichtung keine Firewall; ist `ufw` oder `nftables` aktiv, Port 8001 im Heimnetz
freigeben.

## 7. Einen bestehenden Katalog übernehmen (optional)

Statt neu anzufangen, lassen sich die Kataloge des bisherigen Rechners mitnehmen:
Tags, Bewertungen, Prompts, Sammlungen und die Ähnlichkeitsanalyse.

**Wichtig:** Der Katalog speichert absolute Pfade (z. B. `/mnt/d/media/…` unter WSL).
Die Bilder müssen auf dem neuen Rechner **unter denselben Pfaden** liegen, sonst
gelten sie als fehlend. Liegen sie woanders, den alten Pfad nachbilden, z. B. eine
Platte dort einhängen oder einen symbolischen Link anlegen:

```bash
sudo mkdir -p /mnt/d
sudo ln -s /srv/bilder /mnt/d/media        # alter Pfad → neuer Ort
```

Dann gehört auch der alte Pfad in `Media` → `Root` und in die
`docker-compose.override.yml` (beim Link: beide Pfade, Link und Ziel, einbinden).

**Auf dem alten Rechner** alle Kataloge sichern:

```bash
uv run yamm-backup --all
ls var/backups/            # je Katalog eine .dump und eine .dump.json
```

Die `.dump`- **und** `.dump.json`-Dateien in `var/backups/` des neuen Rechners
kopieren (USB-Stick, `scp`, …).

**Auf dem neuen Rechner** (YAMM einmal gestartet, siehe Schritt 5):

```bash
docker compose stop yamm                                  # Wiederherstellen nur bei gestopptem Server
uv run yamm-restore var/backups/yamm-2026-10-09_120000.dump
uv run yamm-restore var/backups/yamm_privat-2026-10-09_120000.dump   # weitere Kataloge
docker compose --profile app up -d
```

`yamm-restore` nennt die YAMM-Version der Sicherung, fragt nach („ja“) und legt
Kataloge, die es noch nicht gibt, neu an. Eine Sicherung von einer **neueren**
YAMM-Version lehnt es ab – dann zuerst den Code auf diesem Rechner aktualisieren
(Abschnitt 9).

Danach im Katalog **⚙ → „Prüfen & Vorschaubilder“**: das prüft, ob alle Bilder unter
ihren Pfaden gefunden werden („N Bilder fehlen“ in der Kopfzeile nennt die anderen),
und erzeugt die Vorschaubilder neu.

## 8. Hochskalieren mit Upscayl (optional)

Upscayl rechnet mit der Grafikkarte (Vulkan). Der YAMM-Container kann das nicht
selbst; er schickt die Bilder an den kleinen **Upscale-Agenten** und bekommt das
Ergebnis in der Antwort zurück. Der Agent läuft entweder direkt auf diesem Rechner
(Schritte 1–6, braucht hier eine Grafikkarte) oder auf einem anderen Rechner mit
Grafikkarte, z. B. nativ auf einem Windows-PC (Abschnitt 8.1). Er braucht keinen Zugriff
auf die Bilderordner.

1. **Vulkan-Treiber** (AMD/Intel; für NVIDIA den proprietären Treiber installieren):

   ```bash
   sudo apt install -y mesa-vulkan-drivers vulkan-tools
   vulkaninfo --summary          # muss die Grafikkarte zeigen
   ```

2. **Upscayl** für Linux von https://upscayl.org installieren (`.deb`):

   ```bash
   sudo apt install ./upscayl-*-linux.deb
   ls /opt/Upscayl/resources/bin/upscayl-bin /opt/Upscayl/resources/models
   ```

   (Liegt Upscayl anderswo, die Pfade unten entsprechend anpassen.)

3. **Konfiguration** – `yamm-setup linux` hat das schon so eingetragen; nur bei
   anderen Pfaden in `config/yamm.json` anpassen:

   ```json
   "Upscaler": {
     "Binary": "/opt/Upscayl/resources/bin/upscayl-bin",
     "ModelsDir": "/opt/Upscayl/resources/models",
     "Model": "upscayl-standard-4x",
     "Scale": 4,
     "GpuId": 0,
     "OutputDir": "var/upscaled",
     "AgentHost": "172.17.0.1"
   }
   ```

   `AgentHost` ist die Adresse von Docker auf diesem Rechner (`ip -4 addr show docker0`
   zeigt sie, meist `172.17.0.1`): so erreicht der Container den Agenten, das übrige
   Netz aber nicht.

4. **Container mit dem Agenten verbinden** – unter Linux kennt Docker den Namen
   `host.docker.internal` nicht von selbst. Die Vorlage hat dafür schon diesen Eintrag
   in `docker-compose.override.yml`:

   ```yaml
   services:
     yamm:
       extra_hosts:
         - "host.docker.internal:host-gateway"
   ```

5. **Agent als Dienst starten** (läuft dann auch ohne Anmeldung):

   ```bash
   mkdir -p ~/.config/systemd/user
   cp docker/upscale-agent/yamm-upscale-agent.service ~/.config/systemd/user/
   # liegt das Projekt nicht in ~/projects/YetAnotherMediaManager: WorkingDirectory anpassen
   systemctl --user daemon-reload && systemctl --user enable --now yamm-upscale-agent
   sudo loginctl enable-linger "$USER"
   journalctl --user -u yamm-upscale-agent -f
   ```

6. `docker compose --profile app up -d`, dann im Katalog Bilder auswählen und unter
   **„⋯ Mehr“ → „Hochskalieren“** testen.

### 8.1 Agent auf einem Windows-PC

Hat der Server keine geeignete Grafikkarte, rechnet ein Windows-PC im Heimnetz. Die
Bilder gehen per HTTP hin und zurück; es ist keine Freigabe und kein Laufwerk nötig.

**Auf dem Windows-PC:**

1. [Upscayl](https://upscayl.org) für Windows installieren (Standardpfad
   `C:\Program Files\Upscayl`), für Videos [Video2X](https://github.com/k4yt3x/video2x) 6
   (Standardpfad `C:\Program Files\Video2X Qt6`), dazu [uv](https://docs.astral.sh/uv/)
   und Git.
2. Das Projekt in einen **Windows**-Ordner klonen (nicht nach `\\wsl$`), z. B.
   `git clone https://github.com/mididevelop/YetAnotherMediaManager C:\applications\upscale-agent`.
3. In einer **Administrator-PowerShell**, mit der IP des Debian-Servers:

   ```powershell
   cd C:\applications\upscale-agent
   powershell -ExecutionPolicy Bypass -File docker\upscale-agent\install-windows.ps1 -AllowFrom 192.168.1.20
   ```

   Das Skript legt `config\upscale-agent.json` mit einem zufälligen `AgentToken` an
   (liegt Upscayl oder Video2X woanders, dort `Binary`/`ModelsDir`/`Video2xBinary`
   anpassen und die Aufgabe „YAMM Upscale-Agent“ in der Aufgabenplanung neu starten),
   richtet den Autostart bei der
   Anmeldung ein, öffnet Port 8010 in der Windows-Firewall **nur** für den Server und
   gibt am Ende `AgentUrl` und `AgentToken` aus.

   Läuft auf dem PC schon ein Agent in WSL, diesen vorher abschalten
   (`systemctl --user disable --now yamm-upscale-agent`): beide brauchen Port 8010.
   Dem PC im Router eine feste IP geben, sonst stimmt `AgentUrl` irgendwann nicht mehr.

**Auf dem Debian-Server:**

4. In `.env` die Adresse des PCs eintragen:

   ```bash
   YAMM_AGENT_URL=http://192.168.1.10:8010
   ```

5. In `config/yamm.json` im Abschnitt `Upscaler` den Token vom PC eintragen:

   ```json
   "AgentToken": "<Token aus Schritt 3>"
   ```

6. Prüfen und YAMM neu starten:

   ```bash
   curl -H "Authorization: Bearer <Token>" http://192.168.1.10:8010/health
   docker compose --profile app up -d --force-recreate --no-deps yamm
   ```

   `--force-recreate` ist hier nötig: `restart` liest die `.env` nicht neu ein, und ein
   einfaches `up -d` lässt den Container laufen, wenn sich nur `config/yamm.json`
   geändert hat (siehe „Einstellungen übernehmen“ in Abschnitt 9).

   `curl` muss `"available":true` und die Modelle zeigen; die Statusseite (⚙ → Status)
   zeigt den Agenten dann als bereit. Die Schritte 1–5 aus Abschnitt 8 entfallen.

Der Agent läuft, solange jemand am PC angemeldet ist. Sein Protokoll steht in
`C:\applications\upscale-agent\var\logs\upscale_agent.log`; `docker\upscale-agent\start-windows.ps1` startet
ihn zum Zuschauen in einem Fenster. `install-windows.ps1 -Uninstall` entfernt Autostart
und Firewall-Regel wieder.

## 9. Betrieb

**Einstellungen übernehmen:** YAMM liest seine Einstellungen nur beim Start.

| Geändert | Befehl |
| --- | --- |
| `.env`, `docker-compose.override.yml` | `docker compose --profile app up -d` |
| nur `config/yamm.json` | `docker compose --profile app restart yamm` |
| beides oder unsicher | `docker compose --profile app up -d --force-recreate --no-deps yamm` |

**Aktualisieren** (neues Release):

```bash
git pull                                       # Vorlagen, Werkzeuge, docker-compose.yml
docker compose --profile app pull yamm         # mit YAMM_IMAGE (5a)
# oder: YAMM_VERSION=$(uv run yamm-version) docker compose --profile app build   (5b)
docker compose --profile app up -d
```

Datenbank-Änderungen spielt YAMM beim Start selbst ein. Vorher eine Sicherung
schadet nicht (⚙ → „Datenbank-Sicherung …“ → „Jetzt sichern“).

**Upscale-Agent aktualisieren** (wenn ein Release ihn ändert, z. B. Videos in 0.86.0),
in einer PowerShell auf dem Windows-PC:

```powershell
cd C:\applications\upscale-agent
git pull
Stop-ScheduledTask -TaskName "YAMM Upscale-Agent"
# die Aufgabe hält an, ihre uv/python-Prozesse nicht: beenden, sonst hält der alte Agent Port 8010
Get-CimInstance Win32_Process | Where-Object CommandLine -like "*yamm-upscale-agent*" |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-ScheduledTask -TaskName "YAMM Upscale-Agent"
```

Endet die Aufgabe gleich wieder (Ergebnis 1 in der Aufgabenplanung), zeigt
`docker\upscale-agent\start-windows.ps1` von Hand gestartet den Grund. Ein zu altes Python
(z. B. eine 3.15-Vorabversion, Meldung „module 'builtins' has no attribute 'sentinel'“)
beheben `uv self update`, `uv python install 3.15.2` und
`uv sync --no-default-groups --python 3.15.2`.

Neue Schlüssel aus `docker\upscale-agent\upscale-agent.windows.json` (z. B.
`Video2xBinary`) von Hand in `config\upscale-agent.json` übernehmen, das Installskript
überschreibt eine vorhandene Datei nicht.

**Stoppen und starten:**

```bash
docker compose --profile app stop      # anhalten
docker compose --profile app up -d     # wieder starten
```

`docker compose down -v` löscht zusätzlich die **Datenbank** – nur verwenden, wenn
das gewollt ist.

**Sicherungen** liegen in `var/backups/` (bzw. dem im Dialog gewählten Ordner). Sie
sollten zusätzlich auf eine andere Platte oder in eine Cloud kopiert werden – eine
Sicherung auf derselben Platte hilft nicht, wenn die Platte ausfällt.

## 10. Fehlersuche

| Problem | Ursache / Lösung |
| --- | --- |
| `permission denied … docker.sock` | nach `usermod -aG docker` nicht neu angemeldet |
| `yamm` startet immer wieder neu | `docker compose logs yamm`; oft falsches Passwort in `Database` → `Url` oder ein Tippfehler in `config/yamm.json` |
| Version zeigt `0+unknown` | Build ohne `YAMM_VERSION=$(uv run yamm-version)` |
| `no configuration file provided: not found` | Befehl nicht im Projektordner gestartet (`cd ~/projects/YetAnotherMediaManager`) oder Repository noch nicht geklont (Schritt 3) |
| Bilder „fehlen“ / Ordner „nicht erreichbar“ | Ordner nicht in `docker-compose.override.yml` eingebunden oder unter einem anderen Pfad als auf dem alten Rechner |
| Ordner unter `var/` gehören `root` | `var/` bzw. `darktable/` vor dem ersten Start nicht angelegt: `sudo chown -R "$USER": var darktable` |
| „Hochskalieren“ gesperrt, Hinweis „… uv run yamm-upscale-agent“ | Agent läuft nicht (`systemctl --user status yamm-upscale-agent`), `extra_hosts` fehlt oder `AgentHost` passt nicht zu `docker0`; Agent auf Windows: Aufgabe „YAMM Upscale-Agent“ läuft nicht, PC nicht angemeldet, Firewall-Regel ohne die Server-IP oder `YAMM_AGENT_URL` falsch |
| Hinweis „HTTP 401 … AgentToken“ | `AgentToken` in `config/yamm.json` stimmt nicht mit `config\upscale-agent.json` auf dem PC überein, oder YAMM wurde nach der Änderung nicht neu gestartet (`docker compose --profile app restart yamm`) |
| Geänderte `YAMM_AGENT_URL` wirkt nicht | `restart` liest die `.env` nicht: `docker compose --profile app up -d`; prüfen mit `docker exec yamm printenv YAMM__Upscaler__AgentUrl`. Eine gleichnamige Variable in der Shell hat Vorrang vor der `.env` |
| Im Netz nicht erreichbar | `YAMM_BIND=0.0.0.0` in `.env`, danach `up -d`; Firewall prüfen |

Mehr Einzelheiten zu allen Funktionen stehen in der [README](../README.md).
