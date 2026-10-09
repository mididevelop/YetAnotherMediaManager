# Setup templates

Neutral templates of YAMM's local config files: no user names or paths of one
computer, only `${HOME}` and `${USERPROFILE}`. `yamm-setup` turns them into the files
this computer uses (none of them is committed):

```bash
uv run yamm-setup linux          # Linux (e.g. Debian 13), Docker Engine
uv run yamm-setup windows-wsl    # Windows with WSL 2 and Docker Desktop
```

| Written | From |
| --- | --- |
| `config/yamm.json` | `common/yamm.json` merged with `<platform>/yamm.json` (sections recursively) |
| `.env` | `common/.env` with your user and group id |
| `docker-compose.override.yml` | `<platform>/docker-compose.override.yml` |

It also creates `var/` and `darktable/` (Docker would create missing ones as root).
Existing files are kept; `--force` replaces them and saves the old ones as `*.bak`.
Afterwards it checks that every `${…}` resolves and every mounted folder exists, and
names what is missing.

## Variables

The config keeps the variables; YAMM resolves them each time it starts, natively and
in the container (`docker-compose.yml` hands `HOME` and `USERPROFILE` over):

* `${NAME}` – an environment variable; unset or empty is an error naming the key.
* `${NAME:-default}` – with a default, which may contain variables itself:
  `${PICTURES:-${HOME}/Bilder}`.
* `$${` – a literal `${`.

Docker Compose resolves the same variables in `docker-compose.override.yml`.

| Platform | Variable | Means |
| --- | --- | --- |
| Linux | `${HOME}` | `/home/<user>` |
| Windows (WSL) | `${USERPROFILE}` | the Windows profile folder as seen from WSL, `/mnt/c/Users/<name>` |

Windows hands `USERPROFILE` to WSL only when asked to – once, in Windows (PowerShell or
`cmd`), then restart WSL:

```
setx WSLENV USERPROFILE/p
wsl --shutdown
```

(`/p` translates the Windows path `C:\Users\<name>` into the WSL path.)

## What to adjust afterwards

* `Media` → `Root` and the mounts in `docker-compose.override.yml`: the picture folders
  (`${HOME}/Bilder` resp. `${USERPROFILE}/Pictures` to start with). The catalog stores
  absolute paths, so the container must see every folder at the same path.
* `Upscaler`: Upscayl's paths (Linux: `.deb` in `/opt/Upscayl`; Windows: the default
  installation in `C:\Program Files\Upscayl`). Not needed without upscaling.
* `Darktable`: only for the one-time import from Darktable.
* `.env` and `Database` → `Url`: the same PostgreSQL user and password.

Step-by-step installation on Debian 13: [docs/installation-debian.md](../docs/installation-debian.md).
