# YetAnotherMediaManager (YAMM)

Mono-repo for media management tools (Python 3.15, FastAPI, PostgreSQL + pgvector, React/TypeScript).

## Layout

```
src/yamm/
├── shared/                 # DB engine/sessions, config parser, logging, file utils
└── apps/
    ├── prompt_manager/     # prompt sidecars (*.json next to the images): parse, store, link
    ├── darktable_manager/  # read-only access to the Darktable library DB
    ├── thumbnail_viewer/   # FastAPI + React catalog (hosts prompts and duplicates)
    ├── upscaler/           # Upscayl / Vulkan CLI wrapper (subprocess, no PyTorch)
    ├── duplicate_finder/   # imagededup CNN features in pgvector (router, no own app)
    ├── name_tagger/        # artists, series and characters in paths become tags (no own app)
    ├── semantic_search/    # SigLIP 2 vectors: search by content, tag suggestions (router)
    └── captioner/          # titles and descriptions by a vision-language model (router)
setup/                      # neutral config templates (linux, windows-wsl) for yamm-setup
config/                     # this computer's config (yamm.json, written by yamm-setup)
docs/                       # installation guide (Debian 13)
tests/
```

## Setup

```bash
uv sync
uv sync --extra ml        # imagededup + CPU-only torch (duplicate scans)
uv sync --extra ml --extra clip   # + transformers (semantic search, SigLIP 2)
uv sync --extra video     # PyAV: videos in the catalog (poster frames, length)
uv sync --extra raw       # rawpy + exifread: camera RAW files (preview, EXIF)
uv run yamm-setup linux   # or windows-wsl: config/yamm.json, .env, docker-compose.override.yml
uv run pytest
uv run ruff format . && uv run ruff check .
uv run basedpyright       # type check of src/ (needs every extra: uv sync --all-extras)
```

The configuration is `config/yamm.json` (JSON) or `config/yamm.conf` (Apache-style
key-value, allows comments); both have the same sections and keys, repeated keys
(`Root`) become JSON lists. YAMM finds it from any sub-folder of the project; with both
files present `yamm.json` wins (with a warning). `$YAMM_CONFIG` points to another file or
to a folder holding one of them. The examples below use the Apache notation
(`<Media> Root` = `"Media": {"Root": [...]}`).

`setup/` holds neutral templates of the local config files (no user names or paths of
one computer); `uv run yamm-setup linux|windows-wsl` writes `config/yamm.json`, `.env`
and `docker-compose.override.yml` from them, see [setup/README.md](setup/README.md).
Config values may name environment variables: `${HOME}/Bilder`,
`${USERPROFILE}/AppData/Local/darktable` (Windows profile folder in WSL, via
`WSLENV=USERPROFILE/p`), `${NAME:-default}`; an unset one without default is an error
naming the key.

### Shell completion

`scripts/yamm-completion.bash` completes the `yamm-*` commands (options, catalogs,
folders, backup archives), called directly or as `uv run yamm-…`, and adds the shortcut
`yamm` for the usual Docker commands, run in the project folder from anywhere:
`yamm up|db|down|stop|restart|ps|logs [-f]|pull|update|build|version|status`,
`yamm exec yamm-…` (running container), `yamm run yamm-…` (own container, server
stopped), `yamm psql [catalog]`, `yamm shell`, `yamm cd`; `yamm help` lists them.
`yamm update` is `git pull --ff-only`, pulling the image and restarting. Load it in
`~/.bashrc` after bash-completion (`YAMM_DIR` names another project folder):

```bash
source ~/projects/YetAnotherMediaManager/scripts/yamm-completion.bash
```

## Versioning

YAMM follows [Semantic Versioning](https://semver.org) (`MAJOR.MINOR.PATCH`); the git
tag is the only place the version is written down (`hatch-vcs`, `[tool.hatch.version]`
in `pyproject.toml`). The UI shows it next to the title, `/api/version` and
`uv run yamm-version` print it, and the server and `yamm-initdb` log it at start (in the
container: `docker compose logs yamm`). A catalog migrated by a newer YAMM stops
`yamm-initdb` with a message naming this version and the fix (update the image or
restore a backup of this version) instead of an Alembic traceback.

"ⓘ" next to the version opens **"Über YAMM"** (`GET /api/about`): the YAMM, Python and
system versions; PostgreSQL, pgvector, the catalog and its schema revision (Alembic);
the AI models in use with what they are for and the version actually downloaded (the
commit in the Hugging Face cache for the captioner and the semantic search, the weights
file of the duplicate finder's ResNet-50; "noch nicht heruntergeladen" before the first
use, a missing extra is named) and the Upscayl model; and the versions of the main
libraries (FastAPI, SQLAlchemy, torch, transformers, imagededup, PyAV, …). Nothing is
loaded or downloaded for it.

| Change | Bump | Examples |
|---|---|---|
| Needs action on update / incompatible | MAJOR | config key renamed, CLI option removed, JSON/XMP export format changed, irreversible migration |
| New, compatible feature | MINOR | new tab or endpoint, new Alembic migration that only adds |
| Bug fix | PATCH | no schema or config change |

While the version starts with `0.` a MINOR release may also be incompatible; `1.0.0`
follows once YAMM has replaced Darktable in daily use. Every Alembic migration is at
least a MINOR release.

Releases are made with `scripts/release.py` from a clean, pushed `main` whose CI run
is green. It moves "Unreleased" in `CHANGELOG.md` under the new version (heading with
date, optional summary line, compare links), commits "Release X.Y.Z", creates the
annotated tag `vX.Y.Z` and, after asking, pushes both at once; the tag starts the image
workflow (`:X.Y.Z`, `:X.Y`, `:latest` on GHCR).
The release workflow (`.github/workflows/release.yml`) creates the GitHub Release of the tag from
its CHANGELOG section (with a link to the changes since the previous tag); run by hand
(Actions → Release, with a tag) it creates or refreshes the Release of an existing tag.

```bash
uv run scripts/release.py minor -s "One line on what the release brings" --dry-run
uv run scripts/release.py minor -s "One line on what the release brings"
# major | minor | patch (from the latest tag) or X.Y.Z; --yes pushes without asking,
# --skip-ci skips the CI check (needs gh), --trailer adds a line to commit and tag
```

When GitHub Actions does not run (queued, no minutes left), the image can be built on this
computer instead: `--build` runs `docker compose --profile app build yamm` with the new
`YAMM_VERSION` after tagging, `--up` also restarts the `yamm` container with it. The image
gets the name `YAMM_IMAGE` from `.env`; a later `docker compose pull` replaces it with the
one on GHCR (other computers pulling from GHCR wait for the image workflow).

```bash
uv run scripts/release.py minor -s "…" --skip-ci --up
```

The image workflow (`.github/workflows/image.yml`) builds a release tag only when
`CHANGELOG.md` has its section (`## [0.2.0]`); otherwise it fails before anything is
pushed.

Commits after a tag get a development version such as `0.2.1.dev3+g1a2b3c4`
(`.dYYYYMMDD` with uncommitted changes). `uv run` reinstalls the project after every
commit or tag (`cache-keys` in `pyproject.toml`), so the version stays current. The
frontend `package.json` files are private and keep `0.0.0`.

## Tests

- `tests/` unit tests; `tests/integration/` need PostgreSQL (skipped if unreachable).
  They use their own database `yamm_test` (dropped, recreated and migrated per run), the
  browser tests `yamm_e2e`; the real `yamm` database is never touched. Two safety nets:
  only databases named `*_test` / `*_e2e` can be recreated, and during tests every
  YAMM engine on another database fails the test (an app built without `database=`
  would otherwise fall back to `yamm`).
- `tests/e2e/` drive both UIs with Playwright/Chromium against real servers, the built
  frontends and a throw-away database `yamm_e2e`. They run last and are skipped unless:

  ```bash
  npm run build
  uv run playwright install --with-deps chromium   # system libs need sudo once
  ```

  Only browser tests: `uv run pytest -m e2e`; without them: `-m "not e2e"`.
  Failing browser tests leave a screenshot in `var/e2e/`.
- `npm test` runs the frontend unit tests (pure TypeScript modules such as
  `slideshow/playlist.ts`) with `node --test`; Node ≥ 23 reads TypeScript itself, so no
  test framework is needed. CI runs them after the frontend build.
- `YAMM_NO_SKIP=1` turns every skip into a failure (used by CI).
- Tests marked `clip_model` run the real SigLIP model (`clip` extra, ~1.5 GB download
  once); they are deselected unless `YAMM_CLIP_MODEL=1`.
- CI (`.github/workflows/ci.yml`) runs the pre-commit hooks, the frontend builds and all
  tests with a `pgvector/pgvector:pg18` service on every push and pull request.

### Pre-commit hooks and dependency updates

`.pre-commit-config.yaml` checks every commit: ruff (fix + format, the version from
`uv.lock`), the types of `src/` (basedpyright, `[tool.basedpyright]` in `pyproject.toml`,
mode "standard" plus chosen rules of "strict"; it resolves the imports of every module, so the `.venv` needs all extras;
CI checks it in its own job), the frontends' TypeScript (`npm run typecheck`, only when `.ts`/`.tsx` files
change), merge conflicts, files over 1 MB, YAML/TOML syntax, trailing whitespace and
final newlines (`json_prompt_examples/` stays untouched). Once per clone:

```bash
uv run pre-commit install
uv run pre-commit run --all-files   # everything at once
```

A fixing hook (ruff, whitespace) changes the files and stops the commit: check the
changes, `git add` them and commit again. `git commit --no-verify` skips the hooks.

Dependabot (`.github/dependabot.yml`) opens update pull requests every Monday for the
Python packages (uv), the frontends (npm), the base images of the YAMM image and the
GitHub Actions; minor and patch updates come grouped, one pull request per ecosystem.

## Database

PostgreSQL 18 with `pgvector` runs in Docker; the defaults match `<Database> Url` of
the setup templates (`yamm:yamm@localhost:5432/yamm`). User, password and port come
from `.env` (written by `yamm-setup`). The database only listens on this computer
(`127.0.0.1`); `POSTGRES_BIND=0.0.0.0` in `.env` opens it to the network, so set a
`POSTGRES_PASSWORD` of your own first.

```bash
docker compose up -d      # starts yamm-postgres, creates the vector extension on first start
docker compose ps         # wait for "healthy"
uv run yamm-initdb        # alembic upgrade head for every catalog (idempotent)
docker compose down       # stop (data persists in volume yamm_postgres-data)
docker compose down -v    # stop and delete all data
```

The container starts PostgreSQL with `random_page_cost=1.1` (index lookups cost about as
much as reading the table on an SSD or with the catalog in memory) and `jit=off` (the
catalog's queries are short; compiling them only delays them). With a large catalog
this makes filtering noticeably faster; an older container takes it after
`docker compose up -d` recreates it. A PostgreSQL of your own can do the same with
`ALTER SYSTEM SET random_page_cost = 1.1; ALTER SYSTEM SET jit = off;`.

Most of a large catalog are its embeddings and their HNSW indexes (with 50 000 images
about 1 GB). The container therefore gets `shared_buffers=1GB` (indexes stay cached),
`effective_cache_size=4GB`, `maintenance_work_mem=1GB` (an HNSW index is built in memory;
with Docker's 64 MB a restore or reset rebuilds it many times slower),
`max_parallel_maintenance_workers=2` with `shm_size: 2g` (a parallel HNSW build keeps
its graph of up to `maintenance_work_mem` in `/dev/shm`, so it must be clearly larger),
and 60 s to shut down cleanly
(a killed PostgreSQL loses its statistics, autovacuum then starts late). On a small
server lower them in `.env`: `POSTGRES_SHARED_BUFFERS` (about a quarter of the RAM),
`POSTGRES_EFFECTIVE_CACHE_SIZE`, `POSTGRES_MAINTENANCE_WORK_MEM`, `POSTGRES_SHM_SIZE`
(about twice `POSTGRES_MAINTENANCE_WORK_MEM`).

YAMM runs `ANALYZE` on the tables it changed after mass changes (imports, analyses,
restore, reset, relocating), so the planner knows the new data at once; the large tables
are vacuumed and analysed earlier than PostgreSQL's default (after 5 % / 2 % changed
rows instead of 20 % / 10 %).

**Scheduled maintenance per catalog.** Each catalog has its own schedule, set in
"Kataloge verwalten …" (tab "Wartung": "alle *n* Tage ab *hh*:00 Uhr"; default every 7
days from 03:00, `0` days: only by hand). The server checks the schedules of *all*
catalogs every ten minutes, also of those not in use, and runs a due one on its own job
queue "Wartung" (in the job overview, cancellable between two tables): it deletes the
CNN embeddings of images removed from the catalog more than `<Maintenance> PruneAfterDays`
ago (default 30; an image added again within that time needs no new analysis), then runs
`VACUUM (ANALYZE)` on every table and rebuilds the HNSW index of a vector table once a
fifth of its vectors were deleted or replaced since the last rebuild (`<Maintenance>
ReindexThreshold 0.2`, `0`: never; deleted vectors stay in an HNSW graph as dead entries
until then). None of it blocks the catalog: the rebuild runs `REINDEX INDEX
CONCURRENTLY`, the old index serves until the new one is ready (`<Maintenance>
ReindexMemory`, e.g. `2GB`, gives it more `maintenance_work_mem` than the server's). Both
indexes are built with `m = 16, ef_construction = 64`; triggers count the changed vectors
in the table `vector_index_churn`, which survives a crash. The CNN embeddings stay
bound to the file path, not to the catalog image: embeddings of files that were never in
the catalog are never pruned, so `yamm-reset` keeps them and a new catalog can copy them. A server that was off at that hour catches up when it runs again.
"Jetzt warten" starts a run at once (`POST /api/maintenance/{database}`). The schedule,
the time of the last run and what it did are stored in the catalog (`catalog_info`, they
travel with backups); the status page shows the last run of the catalog in use.
At every start the server also checks whether PostgreSQL lost its statistics (it keeps
its counters in memory and writes them only on a clean shutdown, so stopping WSL or
Docker abruptly wipes them, and autovacuum then waits for thousands of new changes)
and analyses each catalog concerned in the background.
`<Maintenance> Enabled false` switches the schedule and this check off for this server. The hour is the
server's local time: the container takes the host's time zone (`/etc/localtime`).

**`yamm-db`** does the same by hand, for the catalog in use, `--catalog NAME` or `--all`;
none of its commands blocks a running server:

* `uv run yamm-db status`: size, rows, dead rows and the last (auto)vacuum/analysis of
  every table, indexes never used, the embeddings of removed images (due for pruning /
  within the grace period), the server's memory settings (a warning when they are low)
  and the catalog's schedule. A server stopped without a clean shutdown (e.g. WSL shut
  down) forgets its counters; the report says so, and `yamm-db analyze` gives the
  planner its estimates back.
* `yamm-db analyze` / `yamm-db vacuum`: `ANALYZE` / `VACUUM (ANALYZE)` of every table.
* `yamm-db prune [--dry-run] [--after-days N] [--jobs-days N] [--no-backup]`: deletes the
  embeddings of images removed more than N days ago (`<Maintenance> PruneAfterDays`) and
  finished jobs older than `<Jobs> KeepDays`. It needs a backup younger than a day and
  writes one when there is none; `--dry-run` only counts.
* `yamm-db reindex [--dry-run] [--force]`: shows the HNSW indexes with the share of their
  vectors changed since the last rebuild and rebuilds the due ones online (`--force`: all).
* `yamm-db compact [--table T] [--dry-run] [--no-backup]`: rewrites tables with
  `VACUUM FULL` (default: those with at least a fifth of dead rows) and gives the space
  back to the disk, e.g. after deleting many images. It locks each table completely, so
  it refuses while a server uses the catalog (stop it first), and needs a backup younger
  than a day like `prune`.
* `yamm-db maintain`: the scheduled run (prune the embeddings, vacuum, rebuild worn
  indexes), recorded as the catalog's last maintenance.

### Catalogs

Several separate catalogs (e.g. private, work, a test catalog) are separate PostgreSQL
databases on the same server: the database of `<Database> Url` is the catalog
"Standard", further ones are named after it (`yamm_privat`, `yamm_arbeit`). Names ending
in `_test`/`_e2e` belong to the test suite, so a catalog "Test" gets `yamm_test_cat`.
Each catalog keeps its name, colour, file protection, folder splitting and the folders its
folder view hides in its table `catalog_info`
(part of its backups); the catalog in use is stored in `var/catalog.json`
(`<Database> CatalogStateFile`). Tags, metadata, collections, prompts, jobs and CNN
embeddings belong to one catalog, and so does its folder in the thumbnail cache; trash
and upscale folder are shared.

```bash
uv run yamm-catalog list                         # * = in use
uv run yamm-catalog create Privat [--use] [--protect-files] [--color '#0ea5e9'] \
                           [--embeddings-from Standard] [--tags-from Standard [--skip-tag P]]
uv run yamm-catalog tags Standard Privat [--skip-tag Personen] [--dry-run]
uv run yamm-catalog set Privat --name Familie --no-protect-files
uv run yamm-catalog set Privat --folder-split    # allow "Ordner aufteilen" (off by default)
uv run yamm-catalog set Privat --hotfolder --folder-limit 2500   # see *Hotfolder*
uv run yamm-catalog use Arbeit                   # tools and the next server start use it
uv run yamm-catalog delete Test                  # asks for the name, safety backup first
```

The server and all tools (`yamm-backup`, `yamm-restore`, `yamm-reset`,
`yamm-darktable-import`, `yamm-prompts-import`, `yamm-catalog-check`,
`yamm-catalog-audit`, `yamm-catalog-export`, `yamm-exchange`, `yamm-analyse`, `yamm-upscale`, `yamm-db`) work on the catalog in use; `--catalog NAME`
picks another one. `yamm-initdb` migrates all catalogs. A catalog in use by a server
cannot be deleted. "File protection" is meant for test catalogs whose images belong to
other catalogs too: no XMP export and no deleting into the trash (removing images from
the catalog still works). "Folder splitting" ("⇶ Ordner aufteilen" in the folder view,
see *Ordner*) is off by default and switched on per catalog in "Kataloge verwalten …" or
with `--folder-split`; it is unavailable with file protection. Catalogs not migrated yet
(`yamm-initdb`) read as off.

**Copying tags** between catalogs copies the tag tree only (no image assignments; images
travel with their tags via XMP export and folder import). Tags are matched by their
full path, case-insensitively per level; the copy is additive: existing tags of the
target are never renamed, changed or deleted, new ones get the source's synonyms.
Darktable's `darktable|…` tags are never copied. Left-out tags are left out one by one
(the API takes them individually, `--skip-tag` takes a tag with its sub-tags); a kept
tag below a left-out one still gets that level as a plain structure level. API:
`GET /api/catalogs/{target}/tags-from/{source}` (source tags with image counts and
whether the target has them), `POST` the same with `{"exclude": [...]}`; creating a
catalog takes `tags_from` and `tags_exclude`.

**In the UI** the catalog button at the top left (colour dot, name, 🔒 with file
protection) switches catalogs and opens "Neuer Katalog …" (name, copy tags from, copy
embeddings from, file protection, switch afterwards) and "Kataloge verwalten …": a list
of all catalogs on the left (colour, name, ● in use, symbols of the active options and
the next maintenance), the selected one on the right with name, colour and "Wechseln"
and the tabs "Allgemein" (file protection, "Tags übernehmen …", delete with a safety
backup after typing the name), "Ordner" (splitting, hotfolder, images per folder,
hidden folders) and "Wartung". "Tags übernehmen" shows the source's tag tree with
checkboxes and image counts; unticking a tag unticks its sub-tags, tags the target has
are greyed out. With file protection "Löschen" and "XMP-Dateien schreiben" are disabled.
After a switch the page reloads and forgets the old catalog's filters; other open tabs
reload as soon as they talk to the server again (or get the focus).

The running server switches catalogs itself (`/api/catalogs`: list, create, change,
delete, `POST /api/catalogs/switch`): it takes the instance lock of the new catalog
first (so a catalog used by another server is refused and the old one stays), refuses
while jobs are queued or running, migrates the new catalog, then resumes its jobs and
backup schedule. Every API response names the catalog in use in the header
`X-YAMM-Catalog`. A second server on another catalog runs next to it:
`uv run yamm-thumbnails --catalog Test --port 8002`. If the catalog in use no longer
exists at start, the server falls back to "Standard".

### YAMM in a container

Step-by-step installation on another computer (Debian 13, in German):
[docs/installation-debian.md](docs/installation-debian.md).

`docker compose --profile app up -d` starts YAMM (thumbnail viewer with prompts,
duplicates and backups) next to PostgreSQL on http://127.0.0.1:8001; plain
`docker compose up -d` still starts only the database for the native setup. Only one
YAMM server runs per database: each holds a PostgreSQL advisory lock while it runs, so a
second one (container or native) refuses to start and names the one in use. A container
turned away keeps retrying (`restart: unless-stopped`) and takes over once the native
server stops.

```bash
uv run yamm-setup windows-wsl        # once (or linux): .env, config, media mounts, see setup/
YAMM_VERSION=$(uv run yamm-version) docker compose --profile app build   # once and after code changes (~1.9 GB, CPU torch)
docker compose --profile app up -d
docker compose logs -f yamm
```

* The build context holds no `.git`, so the version comes from `YAMM_VERSION` (see
  [Versioning](#versioning)); without it the UI shows `0+unknown`.
* **Published image:** `.github/workflows/image.yml` builds the image for every release
  tag (`v*`, or by hand: Actions → Image → Run) and pushes it to the GitHub Container
  Registry as `ghcr.io/mididevelop/yamm` (`:0.2.1`, `:0.2`, `:latest`; by hand `:main`,
  `:sha-…`), public like the repository (~380 MB compressed). Another computer sets
  `YAMM_IMAGE=ghcr.io/mididevelop/yamm:latest` in `.env` and runs
  `docker compose --profile app pull yamm` instead of building; no login is needed.
* The image (`docker/yamm/Dockerfile`) builds the frontend, installs the `ml` extra (CPU
  torch for duplicate scans), the `clip` extra (transformers for the semantic search), the
  `video` extra (PyAV with its own ffmpeg, no system package) and `pg_dump` 18; at start it runs `yamm-initdb`, then
  `yamm-thumbnails`. imagededup's C++ extension is compiled for any x86-64 CPU with
  SSE4.2 (`docker/yamm/portable-cc` replaces its `-march=native`), so an image built on
  one computer (or by GitHub) runs on every other. The image holds no Python bytecode
  (~300 MB): the first start compiles it into `var/cache/pycache`
  (`PYTHONPYCACHEPREFIX`) and takes a few seconds longer, later starts reuse it.
* It reads the same `config/yamm.json` or `config/yamm.conf` (mounted read-only); only the values that differ
  are set in `docker-compose.yml` as environment variables `YAMM__<Section>__<Key>`
  (database host `postgres`, listen on `0.0.0.0`, backups with the local `pg_dump`,
  upscaling on the agent).
* `config/`, `var/` (cache, backups, trash, upscale results, logs, CNN weights) and
  `darktable/` are mounted at **the same absolute paths as on the host**: run compose in
  the project folder (or set `YAMM_PROJECT_DIR`). So every path YAMM stores or shows is
  valid natively and in the container.
* **Media folders must be mounted at the same paths** as on the host, since the catalog
  stores absolute paths: every `<Media> Root`, every folder imported into the catalog and
  a backup folder outside `./var`, in `docker-compose.override.yml` (not committed).
  Conversely, a mounted folder appears in the *Ordner* tab only once it is listed under
  `<Media> Root` too. At start the server logs every `Root` that does not exist ("media
  root … does not exist: mount it in docker-compose.override.yml").
* The container runs as your user (`YAMM_UID`/`YAMM_GID`, default 1000) with your `HOME`,
  so written files belong to you and `~` in the config means the same folder.
* **Upscaling runs on the upscale agent** (see *Upscaler*): the container cannot start the
  Windows Upscayl binary nor use the GPU via Vulkan, so it sends each image and video to
  `yamm-upscale-agent`, which normally runs **natively on Windows** (installed e.g. in
  `C:\applications\upscale-agent`, reached at `http://host.docker.internal:8010` or
  `YAMM_AGENT_URL` in `.env`); running it in WSL is the alternative.
  Without the agent the bottom bar says so and nothing else is affected.
* On Windows run Docker Desktop with WSL integration for your distribution and use
  `docker compose` inside WSL: folders in the WSL file system are mounted without the
  slow Windows file sharing (`/mnt/<drive>` stays slower either way).

### Access from other devices

By default YAMM only answers on this computer (`127.0.0.1`). To use it from a phone or
another computer in the home network:

1. **Set a password** – YAMM has no accounts, so without one every device in the network
   could edit and delete images. In the config:
   `"ThumbnailViewer": {"User": "yamm", "Password": "…"}` (`User` defaults to `yamm`).
   The browser asks once (HTTP Basic); every page, API call and image needs it, except
   `/api/health`. Without HTTPS the password crosses the network readable: it keeps
   guests out, not someone recording the traffic.
2. **Open the port** – container: `YAMM_BIND=0.0.0.0` in `.env` (next to
   `docker-compose.yml`, not committed), then `docker compose --profile app up -d`.
   Docker Desktop then listens on the Windows computer's network address, e.g.
   `http://192.168.178.32:8001`; Windows may ask to allow it in the firewall (private
   networks only). Native in WSL: `"Host": "0.0.0.0"` is not enough, because WSL sits
   behind its own NAT; use the container, or WSL's mirrored networking
   (`networkingMode=mirrored` in `%UserProfile%\.wslconfig`).

The native server logs a warning when it listens beyond this computer without a password.

Requests that change something (anything but `GET`/`HEAD`/`OPTIONS`) must come from
YAMM's own page: another web site open in the same browser cannot make it send one
(`Sec-Fetch-Site`, else `Origin` against the host; requests without these headers, e.g.
from scripts, pass). A reverse proxy in front of YAMM without HTTPS has to keep the
`Host` header.

### Migrations (Alembic)

Migrations live in `src/yamm/migrations/versions/`; the URL comes from `config/yamm.json` / `yamm.conf`
(override with `YAMM_CONFIG=...`). After changing an ORM model:

```bash
uv run alembic revision --autogenerate -m "describe change"   # review the generated file!
uv run alembic upgrade head
uv run alembic check                                          # models == migrations?
```

New model modules must be listed in `MODEL_MODULES` in `src/yamm/initdb.py`.

## Upscaler

Calls Upscayl's Vulkan binary (`<Upscaler>` in the config; a Windows `.exe` gets
Windows paths via `wslpath`). `yamm-upscale` and files of the folder view write
`<name>_x<scale>.<format>` to `OutputDir` (default `var/upscaled/`); existing results are
skipped, equal names from different folders are numbered. Catalog images are upscaled
next to their original instead (see below).

```bash
uv run yamm-upscale bild.jpg                    # one image with the configured defaults
uv run yamm-upscale ordner/ -r -s 2 -n remacri-4x   # folder incl. sub-folders
uv run yamm-upscale ordner/ --dry-run           # only print the commands
```

**Upscale agent** (for the YAMM container): `uv run yamm-upscale-agent` starts a small
HTTP service on `127.0.0.1:8010` (`<Upscaler> AgentHost`/`AgentPort`) that runs the
configured binary with its own models and GPU; one image at a time. A YAMM with
`<Upscaler> AgentUrl` (set in `docker-compose.yml`, or `YAMM_AGENT_URL` in `.env`) uploads
each image to it and gets the result back in the answer, so the agent needs no access to
YAMM's media folders and may run on another computer. With `<Upscaler> AgentToken` set
on both sides every request must carry that token; set it whenever the agent listens on
more than localhost (it warns at start otherwise). `AgentPathMap` of older versions is
no longer needed and ignored.

*Natively on Windows* is the usual setup (Upscayl and Video2X are Windows programs, the
GPU is Windows'); see below. *In WSL*, next to YAMM, is the alternative: containers reach
it via `host.docker.internal` even though it only listens on localhost. To start it
automatically with WSL (systemd):

```bash
mkdir -p ~/.config/systemd/user
cp docker/upscale-agent/yamm-upscale-agent.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now yamm-upscale-agent
loginctl enable-linger "$USER"      # keep running without an open WSL terminal
journalctl --user -u yamm-upscale-agent -f
```

*Natively on Windows* (for a YAMM in WSL on the same PC as well as on another computer,
such as a Linux server): clone the project to a Windows folder (not `\\wsl$`), e.g.
`C:\applications\upscale-agent`, install [uv](https://docs.astral.sh/uv/), Upscayl and,
for videos, [Video2X](https://github.com/k4yt3x/video2x) 6, then in an administrator
PowerShell in that folder:

```powershell
powershell -ExecutionPolicy Bypass -File docker\upscale-agent\install-windows.ps1 -AllowFrom 192.168.1.20
```

It writes `config\upscale-agent.json` (from `docker/upscale-agent/upscale-agent.windows.json`,
with a random `AgentToken`), registers the scheduled task "YAMM Upscale-Agent" (starts at
logon, restarts on failure), opens port 8010 in the Windows firewall for the given
addresses only and prints `AgentUrl` and `AgentToken` for the YAMM side (`-Uninstall`
removes task and rule). The agent then runs hidden; `start-windows.ps1` starts it in a
console to watch it, its log is `var\logs\upscale_agent.log`. Stop a WSL agent on the
same PC first (`systemctl --user disable --now yamm-upscale-agent`): both use port 8010.

**Updating the Windows agent** (a release changed the agent, e.g. videos in 0.86.0): in
its folder `git pull` (the clone's `origin` may be the WSL project,
`\\wsl.localhost\<distro>\home\<user>\projects\YetAnotherMediaManager`), add new keys of
`docker/upscale-agent/upscale-agent.windows.json` to `config\upscale-agent.json` (the
installer keeps an existing file), then restart it in a PowerShell:

```powershell
Stop-ScheduledTask -TaskName "YAMM Upscale-Agent"
# the task stops, its uv/python processes do not: end them, or the old agent keeps port 8010
Get-CimInstance Win32_Process | Where-Object CommandLine -like "*yamm-upscale-agent*" |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-ScheduledTask -TaskName "YAMM Upscale-Agent"
```

If the task ends at once (exit code 1 in the task scheduler), start
`docker\upscale-agent\start-windows.ps1` by hand to see why. A Python older than the
project's (e.g. a 3.15 alpha) cannot build it ("module 'builtins' has no attribute
'sentinel'"): `uv self update`, `uv python install 3.15.2`, `uv sync --no-default-groups
--python 3.15.2`. `/health` (with the token) then reports `"video": {"available": true, …}`
once `Video2xBinary` is set.

**Image model on the GPU** (optional, `specs/bildmodell-gpu.md`): the Windows agent can also
run the captioner's model (titles, descriptions, tag proposals, topic names, prompt
conversion) with [llama.cpp](https://github.com/ggml-org/llama.cpp/releases), 1–2 s per
image instead of over a minute on the CPU (RX 5500 XT, 2B model, about 3 GB of graphics
memory). Unpack the build `llama-…-bin-win-vulkan-x64.zip`, download the model as GGUF
together with its image part (`mmproj`), and add to the agent's `config\upscale-agent.json`:

```json
"Captions": {
  "Model": "huihui-ai/Huihui-Qwen3.5-2B-abliterated",
  "LlamaBinary": "C:/applications/llama.cpp/llama-server.exe",
  "LlamaModel": "C:/applications/llama.cpp/models/Huihui-Qwen3.5-2B-abliterated.Q8_0.gguf",
  "LlamaProjector": "C:/applications/llama.cpp/models/Huihui-Qwen3.5-2B-abliterated.mmproj-f16.gguf"
}
```

`Model` is the Hugging Face id the files were made from and must equal YAMM's `<Captions>
Model`, otherwise YAMM keeps using its CPU. More keys: `LlamaDevice` (e.g. `Vulkan0`, with
several GPUs; `llama-server --list-devices`), `LlamaIdle` (seconds until the unused model is
unloaded, default 300), `LlamaContext` (tokens, default 8192). The model is unloaded before
images or videos are upscaled. `/health` then reports `"captions": {"available": true, …}`
and YAMM's status page "Bildmodell auf der GPU". YAMM needs no setting of its own: it uses
the agent of `<Upscaler> AgentUrl` when that has the model and its CPU while the agent is
off or busy (`<Captions> Backend local`: always the CPU).

In the thumbnail viewer's catalog select images (☐ / Ctrl+click), pick model and factor
in the bottom bar and click "Hochskalieren". Jobs queue up and run one image at a time;
the header shows progress and the list per file.

* The result is written **next to the original** as `<name>_x<scale><suffix>` in the
  original's format (`bild.jpeg` → `bild_x2.jpeg`; formats Upscayl cannot write, e.g.
  TIFF, become PNG). An existing result is skipped.
* The **catalog image then shows the result**: path, file name and size change; tags,
  rating, labels, texts, dates and the prompt stay. The original file stays in its
  folder; the image remembers it (`catalog_images.original_*`). The tile shows "⤢ 2×"
  (tooltip: original, size, model), the full-size view "Hochskaliert (2×, model) von …".
* Upscaling again starts from the original; the previous result goes into `TrashDir`.
* The result takes over the vectors of the original (similar-image and semantic search;
  also for videos and GIFs): the content is the same. The analysis only runs when the
  original had none yet.
* **"↶ Original wiederherstellen"** (full-size view, or the bottom bar) shows the original
  again and moves the upscaled file (with its XMP sidecars) into `TrashDir`.
* **Deleting** an upscaled image moves the upscaled file; the original stays with its
  sidecars and prompt JSON unless "Original mit löschen" is ticked in the dialog.
* The folder import skips originals of upscaled images; prompt sidecars still link by
  the original's name. The JSON export describes the upscaled file and adds `original`
  (path, file name, size, model, factor).
* In a catalog with **file protection** nothing is written next to the images: results
  go to `OutputDir` and the image is only marked ("⤢ 2×" links the result), as before.

### Upscaling videos (Video2X, `specs/videoskalierung.md`)

Small videos of catalogs of type **"KI-Bilder"** and **"Digital Art"**
(`Feature.VIDEO_UPSCALE`; no other type, not "Gemischt": videos from a phone or camera are not upscaled) are brought to
**1280 pixels on the long side** (`<Upscaler> VideoMaxSide`) with
[Video2X](https://github.com/k4yt3x/video2x) 6 (`video2x.exe`, Vulkan/ncnn like Upscayl,
model `realesr-animevideov3`, `<Upscaler> VideoModel`). Set `<Upscaler> Video2xBinary`
in the config of the agent: natively on Windows `config\upscale-agent.json` with
`C:/Program Files/Video2X Qt6/video2x.exe` (in WSL: `/mnt/c/Program Files/Video2X
Qt6/video2x.exe`); without an agent YAMM runs it itself.

* The AI factor is the smallest of 2 and 4 that reaches 1280; a larger result is scaled
  down to exactly 1280, aspect ratio kept, even sizes: 640 × 360 → ×2 → 1280 × 720,
  500 × 281 → ×4 (2000 × 1124) → 1280 × 720. Videos of 1280 and more are skipped; ×4 is
  the limit (300 × 200 → 1200 × 800).
* Very small videos lose less detail at **640** on the long side: "auf 640" next to the
  button (`"max_side": 640` in `POST /api/upscale/videos`; the options list the offered
  `sides`). 310 × 174 → ×4 (1240 × 696) → 640 × 360; the file is
  `<stem>_x<factor>_640.mp4`, so it does not clash with the 1280 one. Upscaling again to
  the other size starts from the original and moves the previous result into the trash.
* Select only videos: the bottom bar offers "⤢ Auf 1280 hochskalieren" and "auf 640"
  (tooltip: what becomes of each video). Jobs run on the queue "Hochskalieren", one video at a time (the
  GPU is shared with images); the ⟳ job overview shows progress ("KI" or "kodiert") and
  cancels. Measured on the RX 5500 XT: about 11 frames per second at 640 × 360 ×2.
* Video2X writes a nearly lossless intermediate file (CRF 12); YAMM encodes the final
  `<stem>_x<factor>.mp4` (H.264 CRF 18, AAC, Lanczos where it scales down), which every
  browser plays. It lies next to the original and the catalog video points to it, like an
  upscaled image (original kept and restorable with "↶ Original wiederherstellen");
  with file protection it goes to `OutputDir` and the catalog keeps the original.
* The agent takes videos as tasks (`POST /videos`, `GET /videos/{id}`, `…/file`,
  `DELETE`; up to 4 GiB, unfetched results are dropped after 24 h); `/health` reports
  `video`. API of YAMM: `GET /api/upscale/videos/options`, `POST /api/upscale/videos`
  (`image_ids`), `GET /api/upscale/videos/{job_id}`.
* **Animated GIFs** go the same way (select only GIFs and videos): YAMM writes their
  frames into a lossless video (FFV1) for Video2X and makes an **animated WebP**
  `<stem>_x<factor>.webp` of the result: every frame keeps its display time, the
  transparency is taken from the GIF (scaled with Lanczos), the loop count stays. The
  image upscaler (Upscayl) refuses animated GIFs, it would keep only the first frame.
  Still GIFs are upscaled as images.

## Frontends

The React app is an npm workspace (root `package.json`, one `node_modules` at the repo
root). Shared components live in `src/yamm/shared/frontend` (`@yamm/ui`, consumed as
TypeScript source): `DirectoryPicker` (left column folder tree over `/api/dirs`),
`SidebarLayout`, `Lightbox`, API and formatting helpers. The matching backend endpoints
(`/api/dirs`, `/api/images`, `/api/thumbnail`, `/api/image`) come from
`yamm.shared.media_api.create_media_router` and are restricted to `<Media> Root`.

```bash
npm install && npm run build          # once / after UI changes
uv run --extra ml yamm-thumbnails     # http://127.0.0.1:8001 (without the ml extra: no scans)
```

For UI development run `npm run dev` in the frontend folder (`/api` is proxied).

## Darktable (read-only)

`yamm.apps.darktable_manager` reads Darktable's `library.db` + `data.db` and **never writes
to them**: both files are first copied via SQLite's backup API from a `mode=ro`
connection into `SnapshotDir`, the copies are then opened `immutable=1` with
`PRAGMA query_only`. Configure the paths in `<Darktable>` (for tests: `./darktable/`).

```bash
uv run yamm-darktable-info                # film rolls, ratings, dates, tag hierarchy
uv run yamm-darktable-info --check-files  # also verify every image file exists (slow on /mnt/*)
```

Decoding notes: rating = `images.flags & 7` (6 = legacy reject), reject flag `0x8`;
timestamps are microseconds since 0001-01-01; Windows paths (`D:\…`) map to `/mnt/d/…`
unless `<Darktable> PathMap` maps their folder elsewhere (a library from another computer:
`"PathMap": {"D:\\fotos": "/daten"}`; longest folder wins, Windows folders
case-insensitively);
tag hierarchy is encoded in the name (`parent|child`), internal `darktable|…` tags are
skipped; `tagged_images` lives in `library.db`, tag names in `data.db`. If at least a
tenth of the assignments name tags missing in `data.db`, the two do not belong together
(e.g. `Data` still points to another installation) and the import stops with that message.

### Catalog (PostgreSQL)

The thumbnail viewer's catalog **replaces Darktable**. `uv run yamm-darktable-import`
(or "⇧ Aus Darktable importieren …" at the bottom of the ⚙ menu) snapshots Darktable
and imports it once. The import is strictly additive and safe to repeat: it only adds
images whose Darktable id is unknown, plus the tags they need (the first import takes
all tags); existing images, tags (even renamed or deleted ones) and every edit made in
YAMM stay untouched, only camera data and descriptive fields that are still empty are
filled. Afterwards YAMM owns all data:

| table | content | indexes |
|---|---|---|
| `catalog_images` | path, folder, size, dates, rating, reject, color labels, missing, file damage, camera/exposure, title/description/creator/publisher/rights/notes | `darktable_id` (unique, `NULL` for folder imports), `folder` (+ prefix), `taken_at`, `rating`, `camera_model`, `lens` |
| `catalog_tags` | full `path` (`a\|b`), `name`, `parent_id`, `depth`, synonyms | `path` (unique), `lower(name)`, `parent_id` |
| `catalog_tag_closure` | every (ancestor, descendant) pair incl. self | PK + (descendant, ancestor) |
| `catalog_image_tags` | M:N image ↔ tag | PK (image, tag) + (tag, image) |

`yamm.apps.thumbnail_viewer.catalog.search_images()` filters by several tags in one
grouped query (AND or OR, optionally including sub-tags via the closure; excluded tags
via a `NOT EXISTS` anti-join), rating,
reject state, color labels, folder (optionally recursive) and date range.

### Thumbnail viewer UI

`uv run yamm-thumbnails` (http://127.0.0.1:8001). The tabs (Katalog, Ordner, Prompts,
Serien, Themen, Duplikate, Namen; some depend on the catalog type) stand in the header
next to the catalog switcher, so they stay reachable with the sidebar hidden; the left
column shows what belongs to the open tab. The header has the quick filters; the line
above the grid the number of images ("72.961 Bilder von 75.704": the filter's of the
catalog's), the tile size, "▤ Serien gestapelt", the sort order, the slideshow and ⌨
with the keys. "⧉ Pfad kopieren" (right click on an image, "Dateien" in the selection bar,
full-size view) copies the full path of the selected files, one per line; files on a
Windows drive (`/mnt/f/…`) also as Windows paths. Missing and damaged images are named in the header, the number of tags
over the tag tree. Actions on everything the filter matches ("⧉ Duplikate prüfen",
"▤ Serien erkennen", export) are in the ⚙ menu.


* **Katalog** – catalog folders and the tag tree (checkboxes, hierarchical counts,
  quick filter; ⊘ excludes a tag, as does Alt+click on a tile's tag). The filter bar
  combines tags (AND/OR, incl. sub-tags) and excluded tags ("ohne …": images with any of
  them are left out), stars like in
  Darktable ("ab" ≥, "genau" =, "bis" ≤; "genau" without stars = unrated), color labels
  (any, or all of them via ODER/UND once two are chosen), part of the file name or a
  descriptive field (case-insensitive), camera and lens, a date range (von–bis, both days included),
  the file size (see *Large files*), rejected images
  (hide / show / only), missing images and sort order; filters are remembered per
  browser. Catalog images are served by id (`/api/catalog/images/{id}/thumbnail|file`),
  so their folders need not be listed under `<Media> Root`.
  With a catalog folder chosen, the menu "📁 <Ordner> ▾" at the right of the image count
  makes a series of it ("▤ Ordner als Serie", optionally one per sub-folder, named after
  the folder, by file name) or deletes it (see *Removing and deleting*); its outcome
  stays above the images until closed.
  **Sammlungen** at the top of the column, like Darktable's collections: "+ Filter
  speichern" stores the current filter under a name (table `catalog_collections`, so it
  is available in every browser); a click applies it again, ▶ plays it as a slideshow
  (see *Slideshow*), ✎ renames, 🗑 deletes. The entry matching the current filter is
  highlighted. "Zuletzt verwendet" lists the last
  eight filters that stayed unchanged for a moment (kept per browser). A similarity
  search or a duplicate group is never saved.
  **Alben** (▦, `specs/alben.md`) stand among them: lists of images in an order made by
  hand, e.g. for a slideshow. "+ Album" makes an empty one; "▦ Zu Album …" under "Ordnen ▾"
  in the selection bar appends the selection to an album or makes a new one of it, in the
  order of the grid (a stack with all its images). An image can be in any number of albums.
  An opened album shows all its images, also rejected and missing ones; dragging tiles or
  the buttons ⇤ ← → ⇥ change the order, "Sortieren …" writes it anew (folder/name, date,
  reversed), "Aus Album nehmen" takes images out and leaves them in the catalog. Filters
  narrow an album, another sort order only shows it differently. Moving, renaming and
  upscaling keep an image's place; removed from the catalog it leaves its albums, and
  "↶ Rückgängig" brings it back to its place. Changes to an album itself cannot be undone.
  At most 10,000 images each.
* **Ordner** – file system browsing below `<Media> Root` (tiles and full-size view) with
  a small file manager: "+ Neuer Ordner", "✎ Umbenennen" and "➜ Ordner verschieben …" for
  the folder shown, and "➜ Bilder verschieben …" for the images ticked (checkbox, Ctrl+click,
  "Alle auswählen"). The target is picked in a folder tree (a new folder can be created
  there); before anything moves the dialog shows what the catalog takes along (images,
  prompts, XMP/JSON sidecars) or why it cannot work. Moving works like `yamm-relocate
  --move` (see *Maintenance*): files and catalog paths together, every tag and rating
  stays, images keep their name and move with their sidecars, nothing is overwritten. It
  runs as a catalog job (after a running import or check), is refused while upscales run,
  in a catalog with file protection, for a `<Media> Root` itself and for the trash folder.
  Unlike the command it writes no safety backup: each folder or image is moved back if the
  catalog refuses.
  Folders of other catalogs can be hidden per catalog: "⊘" next to a folder in the tree
  (on hover, also for a `<Media> Root`) hides it with everything below in this catalog,
  "⊘ Ausgeblendete (n)" in the tree's header shows them dimmed with "👁" to show one again;
  "Kataloge verwalten …" lists them in the tab "Ordner" with × (`catalog_info.hidden_dirs`, `PATCH
  /api/catalogs/{db}` with `hidden_dirs`). Hiding is display only: imports, watched
  folders, moving and the checks still reach them; a hidden folder opened from the catalog
  says so ("Einblenden"), and moving or renaming takes the entry along
  (`specs/ordner-ausblenden.md`).
  "⇶ Ordner aufteilen …" (when the catalog allows it, see *Catalogs*; shown for a folder
  holding numbered folders `NN_name`, e.g.
  `to_upscale/01_general` … `26_general`) brings them to at most *Bilder je Ordner* images
  each (default 2500): a folder above it keeps its first images by name and gives the rest
  away; the folders are filled in ascending order, empty and half-full ones alike, first
  with that overflow, then with images taken from the last folders (their last names
  first), which empty out; overflow left over goes into new folders numbered on from the
  highest number (`27_<Name neuer Ordner>`, default the most common name part). A
  *Hotfolder* (e.g. the folder new images arrive in) can be left out. An image moves with
  its XMP and prompt sidecars and with the images of the same name (format variants,
  `_x2` upscales), counted together, so a folder may end slightly below the limit; other
  files and sub-folders stay. The dialog shows every folder before → after; "Leer
  gewordene Ordner löschen" removes the emptied folders unless other files are left in
  them. Runs as a catalog job like moving (`POST /api/files/split`, preview
  `/api/files/split/preview`).
  "Aa Dateinamen vereinheitlichen …" (also "Aa Dateinamen …" for a selection in the
  catalog) renames the catalog files of the folder (optionally with sub-folders) to one
  scheme (`specs/umbenennen.md`): lower case and ASCII, `_` between words, `jpeg` → `jpg`;
  without md5/hex hashes, post ids at the end (`-276295`), the artist the folder rules name,
  filler words at the end (`vp8`, `webm`, `small`, `sfm`, …) and copy counters `(12)`; at
  most 80 characters. A name left empty is made from the image's series and persons, else
  the folder's name. Files of a folder that would be called the same get `-001`, `-002` …
  in the order of their old names (natural sort); files outside the catalog block their
  names, and a name in the scheme already stays (a second run changes nothing, new files
  count on). Format variants (`a.jpg`/`a.png`) keep one stem; XMP and prompt sidecars are
  renamed along. The preview lists old → new with the reason of each change; rows can be
  left out and names given by hand, post ids and hashes can be kept. Runs as a catalog job
  (`POST /api/rename`, preview `/api/rename/preview`; refused with file protection and
  while upscales run): each folder goes to temporary names first, then to the new ones, and
  is renamed back if the catalog refuses. The old names are kept for good
  (`catalog_renames`): the file name filter finds them, the image info shows "Früher", and
  ⚙ → Verlauf → "Umbenennungen" takes a run back (files that still have their new name and
  whose old name is free). `uv run yamm-rename DIR [-r] [--apply]` does the same from a
  terminal (without `--apply` only the preview, with it the server must be stopped).
  Rating, color labels, reject, tags, upscaling, similar images and prompts work
  on catalog images only: "In Katalog aufnehmen" adds a folder (optionally with
  sub-folders) to the catalog first: size and capture date (EXIF) from the file, rating,
  color labels, reject and tags from an XMP sidecar if present (so a YAMM export or
  another DAM tool's data comes back), plus the prompt sidecars next to the images (see
  *Prompts*). Known files and the PNG/WebP variants of an export set are skipped.
  "◎ Überwachen" watches the folder, see *Watched folders*.
  Imported folders are marked in the folder tree: the image count turns green when all
  images of the folder are in the catalog, amber (`im Katalog/alle`) when only some are, and
  a green dot marks folders with imported folders below them; the folder shown says
  "✓ Im Katalog" or "N von M im Katalog".
* **Prompts** – search the prompts, see below.
* **Duplikate** – duplicate scans of catalog images, see *Duplicates*.

**More room for the images:** the sections *Sammlungen*, *Katalog-Ordner* and *Tags*
fold away with a click on their heading (the others take the room; a folded section
names the chosen folder or the number of chosen tags). On wide screens ☰ next to the
title hides the whole column; on narrow ones it opens it as a drawer. Both are remembered
per browser.

**Editing.** All tags and metadata are editable, imported or not. "+ Tag" in the tag
tree creates tags (`Urlaub|2025` creates the hierarchy; existing levels are matched
case-insensitively); every tag can be renamed or deleted (✎ 🗑, own tags are marked ●).
Select images (☐, Ctrl/Shift+click) and use the bottom bar to assign or remove tags,
set the rating, toggle color labels and the reject flag. The stars on a tile rate it
directly; in the full-size view the darktable keys work: `0`–`5` stars, `R` reject,
`F1`–`F5` color labels. The bar keeps compare, similar, ▶ slideshow and 🗑 delete in its
first row; the other actions are in three menus that open upwards: **Bearbeiten** (tag
suggestions, fields, describing, file names, copy/paste of metadata), **Ordnen** (album,
series, variants, RAW+JPEG pair) and **Dateien** (upscaling, originals, PSD → JPEG, GIF
join, video, export, remove from the catalog). With a series or album open, its
controls (order, cover, split, whole stacks) stand in a row of their own.

**Keyboard and compare view** (like Darktable's lighttable and culling):

* In the grid the arrow keys move a cursor (it also follows the mouse), `Shift`+arrow
  extends the selection, `Space` toggles, `Ctrl+A` selects all loaded images, `Enter`
  opens the full-size view, `Esc` clears the selection. `0`–`5`, `R` and `F1`–`F5` act
  on the selection, or on the image under the cursor when nothing is selected.
* "⧉ Vergleichen" in the bottom bar shows 2–4 selected images side by side, scaled to
  the same size; click or `←` `→` picks the active one, which gets the keys above;
  `Esc` closes. "Entfernen" and "🗑 Löschen" sit in the bar's second row.
* **Copy and paste metadata** (Darktable's metadata copy/paste): "Kopieren" (or `Ctrl+C`
  on the image under the cursor) takes a snapshot of one image's rating, reject flag,
  color labels and tags; "Einfügen ▾" chooses the parts and whether labels and tags are
  added ("ergänzen") or set exactly ("ersetzen"), then pastes onto the selection
  (`Ctrl+V` pastes with the last choice). The copy is kept per browser.

**Camera data and descriptive fields** (like Darktable's image information and metadata
editor):

* Camera, lens, exposure time, aperture, ISO and focal length come from Darktable or,
  for folder imports, from EXIF. The full-size view shows them ("📷 SONY ILCE-5000 ·
  1/250 s · f/6.3 · ISO 100 · 145 mm"); the filter bar gets "Kamera" and "Objektiv"
  selects once the catalog has such data.
* Title, description, creator, publisher, rights and notes come from Darktable's
  metadata or an XMP sidecar and are edited with "✎ Felder bearbeiten" (full-size view)
  or "✎ Felder" (bottom bar, several images: fields that differ stay untouched while
  left empty). The search "Name / Text" of the filter bar covers the file name and these fields;
  metadata copy/paste can transfer them. A repeated Darktable import only fills fields
  that are still empty; values changed or cleared in YAMM stay.

**Removing and deleting** (bottom bar, like Darktable's "remove" and "delete"):

* **Entfernen** drops the selected images from the catalog only; files and sidecars stay.
  A later folder import adds them again, the Darktable import does not (removed
  Darktable images are remembered in `catalog_removed`).
* **🗑 Löschen** moves each image file together with its sidecars into the trash folder:
  the XMP sidecars (`a.jpg.xmp`, `a.xmp`) and the prompt JSON (the linked prompt's file,
  `a.json`, `a.info.json` in any case, in an export set `mdata/…/a.json`, and further
  unlinked sidecars whose key is `a`). The confirmation names exactly the files that will move, by
  type (e.g. "2 Bilder, 1 Prompt-Datei (JSON) und 1 XMP-Datei"; asked from
  `/api/catalog/images/delete/preview`). They keep their original path below
  `TrashDir/<date>/` (e.g. `var/trash/2026-10-06/home/…/a.jpg`), so they can be moved
  back. A JSON or XMP named after a stem that another image still uses (`a.png` next to
  `a.jpg`) stays, as does a prompt still linked to such an image. All catalog rows of the
  file (every Darktable version), its embedding and its prompt go. Missing files can be
  deleted too (their sidecars are moved). `<ThumbnailViewer> TrashDir` sets the folder
  (default: an old `<DuplicateViewer> TrashDir`, else `var/trash`).
* **Emptying the trash** (⚙ → "🗑 Papierkorb …", `specs/papierkorb.md`): the dialog lists
  the day folders with files and size and deletes them for good, all or those older than
  the chosen number of days. "Automatisch endgültig löschen" (off by default) does the
  latter once a day; the choice (default 30 days) is stored in `var/trash.json`, its
  defaults are `<Trash> AutoDelete false` and `KeepDays 30`. The trash is shared by all
  catalogs; the job runs on the queue "Wartung". Only folders named `YYYY-MM-DD` (or
  `…_2`) are touched, never one holding an image of any catalog, and nothing at all when a
  `<Media> Root` is the trash folder or lies in it. API: `GET /api/trash`,
  `PUT /api/trash/options`, `POST /api/trash/empty` (`{"folders": ["2026-12-01"]}`).
* **⊖ Ordner aus Katalog entfernen …** (in the "📁 <Ordner> ▾" menu of the catalog page
  and as "⊖ Aus Katalog entfernen …" in the folder view) removes every catalog image
  below a folder, its sub-folders included, from the catalog; no file is touched, so it
  also works with file protection and for a folder that is already gone. The folder and
  the watched folders below it are no longer watched; the removed files are remembered,
  so a watched parent folder does not bring them back (an explicit import does). The
  question names the number of images (`POST /api/catalog/folder/remove/preview`, then
  `POST /api/catalog/folder/remove`). Handy before moving a folder somewhere the catalog
  should not follow.
* **🗑 Ordner löschen …** (in the "📁 <Ordner> ▾" menu at the right of the catalog page
  while a catalog folder is chosen, and in the folder view) moves a whole folder with its sub-folders and every file in it into the
  trash folder. Its catalog images go first, the way 🗑 Löschen deletes them (sidecars,
  prompt JSON, originals of upscaled images), then the rest (files that are not in the
  catalog, empty folders) to the same `TrashDir/<date>/<path>`, so the folder can be
  moved back as a whole. The question names the catalog images, files, size and
  sub-folders (`POST /api/files/delete-folder/preview`); the deletion is a catalog job
  (`folder-delete`). The catalog then forgets what still pointed into the folder
  (prompts, embeddings, watched and hidden folders). Refused with file protection, while
  upscales run, for a `<Media> Root` and for the trash folder; only the catalog in use
  follows. If an image cannot be moved, the folder stays.

**Export** (in the ⚙ menu of the catalog for the current filter, under "Dateien ▾" in the
bottom bar for the selection; `uv run yamm-catalog-export --json FILE|- --xmp [--folder F -r] [--tag T]`):

* **JSON** download: path, size, dates, rating, reject, color labels, tags, missing flag,
  the original Darktable path, camera data, the descriptive fields and the prompt (all
  parts and parameters) per image; for an upscaled image `original` with the original
  file's path, name, size, the model and the factor.
* **XMP sidecars** next to the images (`bild.jpg.xmp`, a background job): `xmp:Rating`
  (`-1` = rejected), `xmp:Label`, `darktable:colorlabels`, `dc:subject`,
  `lr:hierarchicalSubject`, `digiKam:TagsList`, `dc:description` (the own description,
  else the prompt) and the descriptive fields in Darktable's properties (`dc:title`,
  `dc:creator`, `dc:publisher`, `dc:rights`, `acdsee:notes`), readable by Lightroom,
  digiKam, darktable and others. Existing sidecars (e.g. darktable's with its edit
  history) are merged: only these fields are replaced; text fields without a value keep
  what the file has.

### Prompts

Generated images come with a JSON sidecar in the same folder that holds the prompt. Three
layouts are understood: the legacy `*.info.json` (`meta` + flat `info`, also with
`seed:::1234` at the end of the prompt), the canonical image-dedup schema (`meta`,
`prompt {core, starter, ending, negative}`, `gen {model, sampler, seed, steps, cfgScale}`)
and the flat Tornado export (`filename`, `prompt`, `cfgScale`, `resolution`). A prompt
belongs to the catalog image whose name without extension equals `meta.id` / `filename`
(or the sidecar's own name, `a.info.json` → `a.jpg`). The files are only read.

**Export sets** (Tornado, AIMG+, module `yamm.shared.export_sets`) keep images and
prompts in separate, partly hidden folders:

```text
<set>/img/NAME.jpg                                  (AIMG+)
<set>/img/.jpeg/NAME.jpeg                           (Tornado)
<set>/img/.png/NAME.png, <set>/img/.webp/NAME.webp  (the same image as PNG, WebP)
<set>/mdata/.json/NAME.json, <set>/mdata/.txt/NAME.txt
```

The prompts of a set belong to the images of the whole set. Only one file per name goes
into the catalog: the JPEG, without it the PNG, then the WebP. The others are *variants*:
the folder import skips them ("N Varianten (PNG/WebP) nicht aufgenommen"), the tile of
the catalog image shows "⧉ PNG WEBP" (the paths in its tooltip, API field `variants`).
Variants imported before are removed from the catalog (files stay) by the next folder
import and by "🖼 Prüfen & Vorschaubilder", as long as their preferred file is catalogued.

* **Reading**: automatically when a folder is added to the catalog and after a Darktable
  import; "⟳ Prompts einlesen" in the *Prompts* tab or `uv run yamm-prompts-import
  [FOLDER ...] [-r]` reads every catalog folder (or the given ones). Unchanged files are
  skipped (content hash), changed ones updated; other JSON files are ignored. Sloppy
  JSON is read anyway (line breaks or tabs inside texts, a byte order mark, Windows-1252
  bytes, NUL characters); the files stay unchanged.
* **JSON-Dateien ohne Bild** (*Prompts* tab): the sidecars no catalog image is linked to,
  with the reason. Those without any image of their name next to them (in an export set:
  in the whole set) can be moved into the trash folder, all at once or one by one
  (`POST /api/prompts/unlinked/trash`, `dry_run` only counts); sidecars whose image is
  just not in the catalog, or whose folder cannot be read, stay.
* **Prompts tab**: full-text search (`fox snow`, `"golden hour"`, `beach -night`, English
  stemming) over the prompts grouped by text (equal prompts with different seeds form
  one entry), favorites (★, stored per text), copy, "N Bilder zeigen" opens the catalog
  filtered to exactly these images.
* **Catalog**: the filter bar searches prompts ("Name / Text ▾" → "Prompt") and has
  "Prompt ▾" → mit/ohne; the full-size
  view shows prompt, negative prompt and parameters with copy buttons.
* **Generator filter** (`specs/prompt-auswertung.md`): the section "🎛 Generator" of
  the menu "Prompt ▾" narrows the catalog to a model, a sampler and ranges of steps and CFG scale
  of the images' prompts (filter fields `prompt_model`, `prompt_sampler`, `steps_from/to`,
  `cfg_from/to`); its choices with their image counts come from `GET
  /api/prompts/generators`.
* **📊 Auswertung** (*Prompts* tab), nothing is changed, every entry opens its images:
  * *Generator*: per model, sampler, steps and CFG the images, mean stars of the rated
    ones, the share of good ones (from 4 stars) and of rejected ones
    (`GET /api/prompts/generators`).
  * *Phrasen*: phrases of the prompts (comma-separated parts, weights and brackets
    removed, LoRAs as `lora:<name>`; parts of more than four words give their words) that
    occur clearly more often with good images than with rejected ones and the other way
    round (smoothed log ratio of the shares, at least 1.5×, five images; needs ten good and
    ten rejected images with a prompt; `GET /api/prompts/phrases`).
  * *Passung* (needs the search by content): how well each image fits its prompt, the
    cosine similarity of its SigLIP vector and the prompt text's (its main part, cleaned;
    SigLIP reads 64 tokens). Judged against the other images of the same prompt text
    (robust z-score, from four images) or else against all; from z ≤ −2.5 an image fits
    poorly (rejected ones and images alone with their prompt text are left out). The
    analysis of the search by content also encodes the prompt texts
    (`prompt_clip_embeddings`, one vector per text, also `yamm-analyse --clip`);
    "Fehlende analysieren" starts it (`GET /api/search/prompt-fit`). An image whose
    prompt has variant groups `{a|b}` is compared with the text it shows: each group
    replaced by its alternative chosen as for the coverage, unclear groups left out
    (`semantic_search/variant_fit.py`, `prompt_variant_embeddings`, encoded by the same
    analysis); otherwise the template with all alternatives would make it look poor.
* *Coverage* (`specs/prompt-abdeckung.md`, needs the search by content): "🔍 Abdeckung" in
  the prompt part of the lightbox colours the prompt by what the image shows of it. The
  prompt is cut into short pieces (`prompt_manager/coverage.py`: two to six words, cut
  before motif words like `with` or `against`, German ones too; camera, lens and quality
  words are grey, not judged; Dynamic Prompts weights `{0.7::a|b}` are left out, groups
  drawing several `{2$$a|b|c}`, A1111 alternation `[a|b]` and prompt editing `[a:b:0.4]`
  give each part as a phrase; wildcards `__name__` are grey); each piece is scored like the content tag suggestions (z-score against a
  sample of the catalog). Green: clearly seen (z ≥ 2); amber: clearly weaker than in the
  other images of the prompt text (from four images); in variant groups `{a|b}` the
  alternative the image shows is marked and the others struck through (lead ≥ 1).
  Nothing is called missing: a phrase every image of the catalog shows stays neutral. The
  analysis also queues a job that encodes the phrases (`prompt_phrase_embeddings`, one
  vector per phrase; hours at first with many prompts, it pauses while another analysis runs);
  `GET /api/search/prompt-coverage/{image_id}`. On the card of a prompt with variant groups
  "Varianten ▾" lists per group how many images show each alternative (mean stars,
  rejected ones; a click shows them in the catalog) and each image with its alternatives
  (`GET /api/search/prompt-variants?hash=…`). The section "Abdeckung" of the evaluation
  lists the phrases without a visible effect and those of the clearest one: how much more
  the images whose prompt has a phrase show it than the other images with a prompt (in
  standard deviations; phrases of at least three prompt texts, five images on both sides;
  a correlation, not a cause). Below, the alternatives of all variant groups with their
  images, mean stars, good and rejected ones (`GET /api/search/prompt-coverage`).
* *Families* (`specs/prompt-familien.md`, no search by content needed): "Liste | Familien"
  above the prompt list. Prompt texts whose word pairs overlap by at least 40 % (Jaccard;
  LoRAs and weights left out, a variant group `{a|b}` one word) form a family; the text
  with the most images is the reference, every other one shows its changes as marks
  (`18 → late 20s`, `+ slavic`, `− has`), with images, mean stars and rejected ones.
  "Alle Bilder" shows the family's images in the catalog. Up to 2000 texts every pair is
  compared, above that MinHash signatures pick the candidates (pure Python,
  `prompt_manager/families.py`; `GET /api/prompts/families`, `POST /api/prompts/files`).
* Tables: `prompts` (one row per sidecar, raw JSON kept, generated `tsvector` with a GIN
  index), `prompt_images` (image → prompt), `prompt_favorites`, `prompt_clip_embeddings`,
  `prompt_phrase_embeddings` and `prompt_variant_embeddings` (SigLIP vectors of the
  prompt texts, phrases and texts with the alternatives shown, left out by
  `yamm-backup --no-embeddings`).

**Dates.** Every image gets a date, best source first: the capture date from EXIF or
Darktable, else the creation date of its prompt (converted to local time), else the
file's modification time. A better source replaces a worse one (a prompt date replaces
a file time, never an EXIF date); `catalog_images.taken_source` records the origin and
the tile's date tooltip shows it. Folder imports, prompt imports and the maintenance job
(for images still without a date) apply this, so sorting by date and the date filter
work for generated images too.

### Watched folders

Folders where new images keep arriving (e.g. the output folder of an image generator)
can be **watched**: "◎ Überwachen" in the *Ordner* tab (with or without sub-folders,
like the import) imports the folder right away and then checks it regularly for new
images, which are imported like by "In Katalog aufnehmen" (XMP and prompt sidecars, then
check + thumbnails and the analyses). The *Katalog* tab lists the watched folders under
**Überwacht** with the time of their last check, the number of new images and
unreachable folders; "↻ Jetzt prüfen" checks at once, ✕ stops watching (the images stay).

* `<Watch> IntervalMinutes 10` (default) sets the minutes between two checks, `0` checks
  only on demand; the first check runs when the server starts or switches the catalog.
* Files changed in the last minute wait for the next check (still being written); the
  trash folder is left out.
* Images removed from the catalog ("Aus Katalog entfernen") are not brought back by the
  watch (table `catalog_removed_files`); an explicit "In Katalog aufnehmen" does.
* Watched folders belong to the catalog (table `catalog_watch_folders`); a folder below a
  watched one with sub-folders is covered by it. API `/api/catalog/watch`
  (`GET`, `POST {folder, recursive}`, `DELETE /{id}`, `POST /check`).

**Hotfolder** (catalog option "📥 Hotfolder" in "Kataloge verwalten …" or
`yamm-catalog set NAME --hotfolder`, off by default): a watched folder named exactly
`hotfolder` is not imported where it is. Each check sorts what lies in it into the
numbered folders `NN_name` of its parent (`to_upscale/hotfolder` →
`to_upscale/01_general` …): the last folder is filled up to *je Ordner* images (catalog
option, default 2500, also the default of "Ordner aufteilen"), then new folders count on
(`27_general`). The placed images are imported like new images of a watched folder.
Recognised (see `specs/zip.md`):

* a plain zip with images (and their `.json`) at its top level,
* a media gallery backup: `galleries/general/<name>.jpeg` with `<name>.info.json`,
* a Tornado archive: `<root>/img/.jpeg/<time>.jpeg` with `<root>/mdata/.json/<time>.json`;
  only the JPEGs count (PNG/WebP copies and `.txt` stay in the zip),
* images with their `.json` lying in the hotfolder itself.

An image whose name is in a numbered folder already counts as duplicate and is left out.
A finished zip goes into `hotfolder/_importiert`, a Tornado archive renamed after its first
prompt (`Tornado_2026-07-09T14-06-47.zip`); a zip that cannot be read stays and is
named under the folder in *Überwacht*, together with the last run ("zuletzt 3 Archive ·
120 Bilder · 4 doppelt"). Zips being copied (changed in the last minute, or not readable
yet) wait for the next check. Nothing below a hotfolder is imported by another watched
folder; refused with file protection.

### Missing files and thumbnail pre-generation

Files moved or deleted outside YAMM stay in the catalog. The **maintenance job** checks every catalog
file in a thread pool, sets `catalog_images.missing` (cleared again when a file is back)
and creates the tile thumbnails in advance, so browsing never waits for Pillow:

* runs automatically after every import, or via "🖼 Prüfen &
  Vorschaubilder" in the ⚙ menu of the header (progress and last result in the entry);
* `uv run yamm-catalog-check [--no-thumbnails] [-w THREADS]` does the same headless;
* `<ThumbnailViewer> PregenSizes 256` (several sizes allowed) and `MaintenanceWorkers`
  (default: half the CPUs) configure it.
* it also forgets prompts whose JSON sidecar was deleted on disk; a prompt whose whole
  folder cannot be reached (drive not connected, folder not mounted) stays.

**Consistency check (`yamm-catalog-audit`):** the maintenance job keeps the *files* of the
catalog in order; `uv run yamm-catalog-audit [--no-files] [--limit N] [--json]` compares the
catalog with its folders and looks for inconsistencies inside the database. It only
reads and reports (exit status 1 when it found something):

* media files in a folder of the catalog that are not in it (not counted: files removed
  from the catalog on purpose and PNG/WebP variants of an export set whose JPEG is
  catalogued);
* `*.xmp` sidecars whose image is gone;
* images flagged missing or damaged by the file check;
* upscaled images whose original file is gone (restoring is impossible);
* several catalog rows for one file (other than Darktable versions);
* series with fewer than two images or with a cover from outside, tags without their
  entry in the hierarchy index;
* as hints (they do not change the exit status): a RAW file and the JPEG of the same name
  as two entries, and tags that no image has, neither directly nor by a sub-tag. Nothing is
  deleted; a tag is removed or merged in the tag list of the sidebar.

Only the folders that hold catalog images are scanned, not recursively.

**Cleaning up after deleting outside YAMM:** missing images keep their data (a drive may
just be disconnected). "N Bilder fehlen" in the header shows them; "(entfernen …)" next to
it removes all of them from the catalog after a confirmation that names unreachable
folders (`POST /api/catalog/images/remove-missing`). Their thumbnails go with them; the
folder watch does not bring them back. Deleting with "🗑 Löschen" in YAMM is cleaner: the
file goes into the trash folder with its XMP and prompt sidecars and the catalog follows
at once.

**Checking image files** before an import (no database needed, files are only read):

```bash
uv run yamm-image-check FOLDER... [-n] [-w 2] [--max-megapixels 100] [-l] [-v]
docker compose run --rm --no-deps yamm yamm-image-check /daten/neu      # in the container
```

Every file is read like the import and the thumbnails read it (header, EXIF, the whole
picture) and reported as `FEHLER` (empty, unreadable, truncated, too big for Pillow) or
`WARNUNG` (EXIF damaged, very large, extension does not match the format). Each file is
decoded in a worker process: a file that crashes the decoder or exhausts the memory is
reported as `Absturz` instead of ending the check. `-n` skips sub-folders, `-l` prints
only the paths of broken files (e.g. to move them away), `-v` lists good files too; the
exit code is 1 when a file is broken.

### Videos

Videos (`.mp4 .m4v .mov .avi .mkv .webm .flv .wmv .mpg .mpeg`) are catalog entries like
images: the folder import and the folder watch take them with their XMP and prompt
sidecars (`clip.mp4.xmp`, `clip.json`), they can be tagged, rated, labelled, collected,
moved and deleted (trash folder with sidecars). `catalog_images.media_type` is `video`
and `duration` the length in seconds; width and height come from the video stream, the
date from the container's `creation_time` (`taken_source` `video`, else the file's time).
Run `yamm-initdb` for the two columns.

* The thumbnail is a poster frame about a tenth into the video (the first frame is often
  black), cached like every thumbnail. If that frame is dim (at least 90 % near-black
  pixels: a fade-in, an intro, a title on black), the frames at 20 %, 30 % … 60 % are
  looked at too, and the first one that is not dim (else the least dim one) is taken. The
  similar-image and the semantic search read the same frame. The first catalog check
  after the update (`yamm-catalog-check` or "Katalog prüfen") draws the cached dim
  thumbnails of videos again and forgets the embeddings read from them (once per
  catalog, marker `.posters-<database>` in the cache); the analysis that follows encodes
  the new frames.
* The lightbox of a video has "🖼 Als Vorschaubild": the frame the player stands at
  becomes the poster (`PUT /api/catalog/images/{id}/poster` with `{"seconds": 12.5}`,
  stored in `catalog_images.poster_time` for every catalog image of the file; run
  `yamm-initdb` for the column). Thumbnails are drawn again, the embeddings of the old
  frame are forgotten and the analysis is queued. "Vorschaubild automatisch" (`null`)
  gives the choice back to YAMM. The file is not touched, so file protection allows it.
* Tiles show "▶ m:ss"; the filter bar's "Datei ▾"
  has "alle Dateiarten / nur Bilder / nur Videos / nur PDFs" (`media=image|video|pdf`). A second filter selects a file extension (`extension=mkv`, case-insensitive).
* The lightbox plays the file in the browser (`/api/catalog/images/{id}/file` answers range
  requests, so seeking works). Browsers play mp4/webm (H.264, VP8/VP9, AV1) and sometimes
  mkv or mov; for avi, wmv, flv and mpg the lightbox shows the poster, a note, a download
  link and the button "▶ In Browser-Format umwandeln". While a video has the focus, ← → seek
  instead of paging; click beside it to page again.
* The button (`POST /api/catalog/images/{id}/playback`, state with `GET`, `…/cancel`)
  replaces the video by a playable MP4 in the background on a queue of its own, with a
  progress bar: when the codecs fit MP4 (H.264/VP9/AV1 with AAC/MP3/Opus) the streams are
  repacked in seconds, otherwise the video is encoded as H.264 (crf 23, `veryfast`) with
  AAC. The new file is `<stem>.mp4` next to the old one (`<stem>_1.mp4` … if taken; an
  unplayable mp4 is replaced under its own name) and keeps its modification time. The
  catalog image points to it and keeps tags, rating, texts, prompt, series and embeddings;
  the old file goes into the trash folder with its own XMP sidecars (`clip.avi.xmp`) and is
  remembered as removed, so the folder watch does not bring it back. Refused with file
  protection (the lightbox then only offers the download). The queue is not stored: a
  restart drops a running conversion, and the half written `….mp4.tmp` is removed.
  Playable copies older versions kept in the thumbnail cache (`<id>_play.mp4`) are removed
  by the next catalog maintenance.
* Media filter "Videos zum Umwandeln" (`media=convert`): videos no browser plays as they are.
  The import decides it; videos imported before 0.67.0 are looked at by a short job when the
  catalog is opened (kind `video-check`).
* Needs `uv sync --extra video` (in the Docker image). Without it videos are left out of
  the import with a warning, `GET /api/catalog/stats` shows `video: false`.
* Not for videos: upscaling (refused by name), titles by the image model (skipped), the
  image check, folder splitting and the hotfolder (they handle images only). The
  duplicate scan and the search by content work on the poster frames.
* Pitfall: once PyAV has decoded a video, a process forked by uvloop (uvicorn's loop, i.e.
  `asyncio.create_subprocess_exec`) hangs before `exec`. Start external programs in the server
  with `asyncio.to_thread(subprocess.run, ...)` as `run_upscale_async` does.

### PDF and PSD files

**PDFs** (`.pdf`) are catalog entries like videos: imported with their sidecars
(`doc.pdf.xmp`, `doc.json`), tagged, rated, moved and deleted like images.
`catalog_images.media_type` is `pdf`; width and height are those of the first page at
150 dpi, the date is the document's `CreationDate` (`taken_source` `pdf`, else the file's
time). The thumbnail is the first page (rendered with pypdfium2, a regular dependency),
tiles show "PDF", the lightbox shows the document in the browser's PDF viewer, the filter
"nur PDFs" (`media=pdf`) finds them. Not for PDFs: upscaling, titles and tag proposals
by the image model, folder splitting and the hotfolder. The duplicate scan and the
search by content work on the first page.

**PSD files** (`.psd`, Photoshop) are images: Pillow reads the composite image Photoshop
stores with the layers (saved with "Maximize compatibility", 8 bit per channel; others
are reported as unreadable). Browsers cannot show PSD or TIFF files, so the lightbox, the
folder view and the comparison get a rendered display copy (WebP, longest side 4096 px,
cached like a thumbnail: `/api/catalog/images/{id}/file?display=true`,
`/api/image?path=…&display=true`); downloads and exports keep the file.

* **PSD → JPEG**: "⇄ PSD → JPEG" in the selection bar (shown when PSD files are selected)
  writes the composite image as `name.jpeg` next to each PSD (`name_1.jpeg` … if taken;
  quality 92, ICC profile kept, transparency on white) in a catalog job
  (`POST /api/files/convert` with `image_ids`, `trash`, `quality`; kind `psd-convert`).
  The catalog image then points to the JPEG and keeps its id, tags, rating, texts, prompt,
  series and embeddings (like a moved file). The PSD stays in the folder and is
  remembered as removed, so the folder watch does not import it again; with
  "PSD in den Papierkorb" it goes into the trash folder with its own sidecars
  (`name.psd.xmp`). Refused with file protection; other selected images are skipped.
* PSD files cannot be upscaled (Upscayl cannot read them): convert them first.

### Camera RAW files (`specs/raw.md`)

* Formats: CR2/CR3/CRW, NEF/NRW, ARW/SRF/SR2, RAF, ORF, RW2/RWL, PEF, SRW, DNG, 3FR/FFF/IIQ
  (`shared/files.py: RAW_SUFFIXES`). YAMM never develops RAW files and never writes into
  them.
* Needs `uv sync --extra raw` (`rawpy` with LibRaw bundled, `exifread`; in the Docker
  image). The thumbnail is the JPEG preview the camera embedded, turned upright; if there
  is none or it is too small (the display copy wants 2048 px) the file is developed at
  half size with the camera's white balance; so is a preview that is a crop of the picture
  (Sony embeds 16:9 previews of 3:2 pictures). A big JPEG preview is decoded at a reduced
  scale for thumbnails (1/2 to 1/8, far less memory). The lightbox gets a WebP display copy like
  PSD and TIFF; `?display=false` returns the RAW file itself. Camera, lens, exposure and
  date come from `exifread`, for formats it cannot parse (CR3) from the preview's EXIF.
  Without `LensModel` (manual lenses) the lens is named after `LensSpecification`
  (`105mm F1.4`), for JPEGs too.
  The first catalog check after the update names the lens of images imported before
  (only empty lenses, once per catalog: marker `.lens-names-<db>` in the thumbnail cache;
  progress field `lenses_named`).
* Real RAW files can be checked with `uv run pytest tests/shared/test_raw_samples.py -s`:
  it reads every RAW file in `var/raw-samples/` (not in git; `YAMM_RAW_SAMPLES` names
  another folder) and prints EXIF, preview source, time and peak memory per file; a
  sidecar next to it is read and merged in memory like the XMP export (Darktable's history
  must stay as it is).
* `shared/media.py: open_picture` opens the picture of any media file (Pillow, RAW
  preview, poster frame, first PDF page); thumbnails, the image check and the captioner
  read through it.
* RAW files are media only in catalogs whose type has `raw` (photo, mixed) and only with
  the extra: then the folder import, the folder watch and the folder view take them (size,
  date and EXIF from the RAW file, XMP sidecar `IMG_0001.CR3.xmp`). Otherwise the folder
  import counts them as `skipped_raw` (the import line says why), the watch does not see
  them and the Darktable import leaves new RAW images out (`skipped_raw`; it needs no
  extra, the data comes from Darktable). RAW entries already in the catalog stay.
  `GET /api/catalog/stats` reports `raw`, the status page has a line "RAW-Dateien" in
  catalogs with `raw`.
* RAW entries from the Darktable import get thumbnails and display copies, and the next
  catalog check clears their `unreadable` mark.
* RAW+JPEG: a RAW file and a JPEG of the same name (ignoring case) in the same folder are
  one entry (`thumbnail_viewer/pairing.py`). The RAW file leads (`path`), the JPEG is its
  companion (`companion_path`): thumbnails and the lightbox show the JPEG, the API gives
  `raw` and `companion {path, filename, size}`. Size, date and EXIF come from the RAW file,
  gaps from the JPEG; the RAW file's sidecar wins rating, colours and texts, tags of both
  are joined. A name with several RAW files or JPEGs gives no pair (`ambiguous`). A JPEG
  imported before its RAW file becomes the pair (same id, rating, tags and texts stay); a
  RAW entry gets a JPEG that turns up later (also through the folder watch, which then
  knows the JPEG). Files that are two entries already stay so (`unpaired`).
  A Darktable group of exactly a RAW file and its JPEG becomes one entry; a different JPEG
  rating is dropped and named (`pair_conflicts`), versions stay entries of their own.
* The JPEG goes along with every file operation: moving a RAW file or its JPEG in the
  folder view (or `yamm-relocate --move`) moves both with the sidecars of both
  (`IMG_1.CR3.xmp`, `IMG_1.JPG.xmp`, `IMG_1.xmp`); renaming or relocating a folder moves
  `companion_path`; deleting moves both files and all sidecars into the trash (also when
  a folder is deleted); removing marks the JPEG as removed too, so the folder watch leaves
  it out; splitting folders moves a pair as one image. Upscaling a RAW entry is refused
  (422). The catalog check forgets a JPEG that vanished while its RAW file is there
  (`companions_dropped`) and renders the thumbnail from the RAW preview again.
  `yamm-catalog-audit` counts the JPEG of a pair as known, reads RAW files by the catalog
  type and names RAW+JPEG files that are two entries as a hint (`unpaired`, not an error).
* UI: tiles carry a badge **RAW** or **RAW+JPG**; for a pair the lightbox switches
  between "JPEG" (default) and "RAW-Vorschau" (`/file?display=true&raw=true`) and the info
  panel names both files with their sizes. The filter "Art der Dateien" has "nur RAW"
  (`media=raw`, images with a RAW suffix) in catalogs with `raw`. "⇹ Begleitbild lösen" in
  the info panel (`POST /api/catalog/images/detach-companion`) makes the JPEG an entry of
  its own with a copy of rating, labels, texts, camera data and tags. "⇄ Zu Paar verbinden"
  in the selection bar (selected: a RAW entry and the JPEG entry of the same name and
  folder; `POST /api/catalog/images/join-pair`) keeps the RAW entry, fills its gaps from
  the JPEG entry, joins the tags, takes series and prompt link if it has none and drops
  the JPEG entry. Neither touches a file.

### Where images were taken (GPS, `specs/gps.md`)

* The position (latitude, longitude, altitude) is read from the EXIF GPS block of JPEG,
  TIFF, PNG and WebP files, from RAW files (`exifread`, else the preview's EXIF), from
  videos (ISO 6709 `location` tag of phones) and from an XMP sidecar
  (`exif:GPSLatitude`, used when the file has none). The Darktable import takes Darktable's
  geotag. Columns `catalog_images.gps_latitude`, `gps_longitude`, `gps_altitude` and
  `gps_source` (`exif`, `darktable`, `exchange`, `user`; run `yamm-initdb`).
* The first catalog check after the update reads the positions of images imported before
  (once per catalog, marker `.gps-<db>`, progress field `located`).
* Catalog types "Fotografie" and "Gemischt" (feature `gps`) show it: the lightbox's info
  panel names coordinates, altitude, the nearest place and links to OpenStreetMap; the tab
  **Karte** shows the images of the catalog filter as points and groups (a click zooms in
  or shows the image; "Im Ausschnitt im Katalog zeigen"); "Bearbeiten" → "📍 Ort …" (and
  the context menu) sets or removes the position of the selection by a click into the map,
  pasted coordinates (`48.137, 11.575`, `48°8'13"N 11°34'30"E`, a Google Maps or
  OpenStreetMap link) or the position of a selected image. Undoable (notice, Strg+Z,
  history); a position removed by hand is never brought back by Darktable or the check.
  YAMM never writes positions into image files; the XMP and JSON exports and the exchange
  zip carry them.
* Map tiles: `<Gps> TileUrl` (default `https://tile.openstreetmap.org/{z}/{x}/{y}.png`)
  and `<Gps> TileAttribution`. The browser loads the tiles from there, so that server sees
  which area is looked at (no image, no position list).
* Place names offline: `yamm-geonames download` or "Ortsnamen laden" in the dialog fetches
  GeoNames `cities1000` once (about 10 MB, CC BY 4.0) into `<Gps> GeoNamesDir` (default
  `<CacheDir>/geonames`); lookups run in memory, nearest place within 50 km
  (`yamm-geonames lookup 48.137 11.575`). Names are not stored, they follow the
  coordinates.
* API: `GET /api/gps/status`, `POST /api/gps/points` (`{filter}`), `POST /api/gps/paths`,
  `POST /api/gps/parse`, `PUT /api/gps/location` (403 without `gps`), `GET /api/gps/place`,
  `POST /api/gps/geonames`.

### Joining GIF snippets (experimental)

> **Experimental, off by default.** The detection of the order does not work reliably yet.
> Switch it on with `"GifJoin": {"Enabled": true}` in the config (`<GifJoin> Enabled On` in the
> Apache style); without it the button is hidden and `/api/catalog/gifjoin` answers 404
> (only `GET /api/catalog/gifjoin/status` is available).

Some animated GIFs are snippets of a longer one. Select two or more GIFs of the same pixel
size and choose "Dateien ▾" → "⧉ GIFs zusammenführen". The dialog shows a **proposed order**,
which can be changed with ▲▼ ("Neu vorschlagen" starts over), then writes a new GIF. Every
snippet shows its first and last frame (`GET /api/catalog/gifjoin/{id}/frame?which=first|last`),
so a seam can be judged by eye.

* The order is found from the edges (`yamm.shared.gifjoin`, Pillow only): the last frame
  of one snippet is compared with the first frame of the next, on 48×48 grey thumbnails,
  as such (a cut at a frame boundary) and carried on by one step of the motion, measured
  in units of the usual change between frames. The order with the lowest total is
  proposed (all orders up to 8 snippets, greedy with 2-opt above); each seam is marked
  "passt gut" or "unsicher". It is a proposal only: on test cuts of 24 GIFs the right
  order was found in 82–88 % of the cases (4 snippets from one GIF, 0–3 frames missing at
  the cuts), real snippets with different encodings will do worse. Check the seams.
* `POST /api/catalog/gifjoin/propose` (`image_ids`) returns the order and seams;
  `POST /api/catalog/gifjoin` (`image_ids` in the confirmed order, optional `name`) starts
  the job (`GET /{job_id}`, `POST /{job_id}/cancel`). The snippets must be animated GIFs of
  the same size (422 otherwise); nothing is scaled.
* The result is `<first>_merged.gif` (or the given name; a number is added when taken)
  next to the first snippet, below the upscaler's output folder when the catalog protects
  its files. It becomes a catalog image with the rating, colour labels, texts and tags of
  the first snippet. The snippets stay as they are. Frame durations and the loop count of
  the first snippet are kept. The queue is not stored: a restart drops a running join.

### Exchanging images with another installation (`specs/austausch.md`)

"Dateien ▾" → "📦 Als Zip mit Dateien …" packs the selected images (whole stacks with
"Ganze Stapel"), the same entry in the ⚙ menu all images of the current filter, into a
zip for another YAMM installation: the file the catalog shows,
the JPEG of a RAW+JPEG pair, optionally the original of an upscaled image, their XMP
sidecars and prompt JSON (below `files/`, relative to the folder they share), and the
manifest `yamm-exchange.json` with the catalog data of every image (tags, rating, reject,
colour labels, texts, camera data, prompt; the records of the JSON export). The export is
a catalog job (`zip-export`); the browser downloads the zip when it is done
(`GET /api/exchange/export/{job}/file`). Archives lie in `<CacheDir>/exchange` for a day.

On the other installation, the folder view's "📦 Zip importieren …" uploads the zip
(`POST /api/exchange/uploads`, the zip is the request body), shows what it holds and
unpacks it into the folder shown, by default into a new sub-folder named after the zip
(catalog job `zip-import`). Nothing is overwritten: a file that is already there unchanged
is used as it is; if another file has the name, the image takes a free one with all its
files (`a-001.jpg`, `a-001.jpg.xmp`, `a-001.json`). The files are imported like a
folder (prompts, RAW+JPEG pairs; without RAW files in the catalog type the JPEG of a pair
becomes the image), then the manifest's data is laid over them: new images get exactly
its tags, rating, labels and texts (missing tags are created with their full path);
images that were in the catalog already only get what they lack (tags and labels added,
rating and texts where empty). A thumbnail run and the analysis follow. The import works
with file protection too (it only adds files); cancelling while unpacking removes what
was written. Series, albums and embeddings are not part of the archive.

```bash
uv run yamm-exchange export katzen.zip --folder /media/ki/07_katzen -r [--originals]
uv run yamm-exchange export auswahl.zip --ids 12,13,14
uv run yamm-exchange import katzen.zip /media/import/katzen --catalog privat
```

### Videos from images (`specs/bildvideo.md`)

Catalog images become an MP4, in one of two kinds ("Art"): an **image sequence**
("Bildfolge"), in which every image is one frame (the single images of an animation, a
time lapse), or a **slideshow** ("Diashow"), in which every image stands for seconds. Needs the `video` extra (PyAV); without it the buttons are
missing and `GET /api/image-video` says `{"available": false}`.

* Start with "Dateien ▾" → "🎞 Video erstellen…" in the selection bar (stacks count as all
  their images, up to 10 000 images) or with the 🎞 on a series card in the "Serien" tab
  (all images of the series, in series order). Both start as an image sequence.
* **Slideshow:** starts with "🎞 Video…" in the controls of a running show (its images in
  the order played, also mixed, with its display time, transition and fitting), with the 🎞
  of a collection (on hover; like its show if it keeps settings of its own) or with the 🎞
  next to "▶ Diashow" (the whole filter, up to 10 000 images). Every image stands for 1–60
  whole seconds at 30 fps, or 25 for TVs and players running at 50 Hz. The sizes 720p,
  1080p (default) and 2160p are 16:9 screens whatever the first image is. Images of another
  shape are fitted whole on black, whole on a blurred, darkened copy of themselves, or
  filling the frame (the overhang cut off). Videos, PDFs and rejected images are left out.
* The dialog shows what comes out ("3 Bilder → 12 Frames · 3 s"), the images left out
  (rejected images, videos, PDFs, missing files, images removed meanwhile) and the first
  image, so a wrong order shows before anything is written. Settings: the pace as frames
  per second (1–60, default 4; for the single images of an animation) or as seconds per
  image (0.1–60 s in tenths of a second; for photos: the video holds every image for several
  equal frames), repeat (1–20×) and ping-pong (forwards and back without showing the
  ends twice, so the loop is seamless), order (file name with numbers compared as numbers
  — `frame_2` before `frame_10`, the default —, flowing, the grid's order or the date taken, also
  reversed), size (like the first image, or a short edge of 720, 1080 or 2160 px; the long
  edge is at most 3840 px), file name, and whether the video takes the rating, colour
  labels, texts and tags of the first image (default on). The browser remembers the
  settings per catalog and kind (`localStorage`, `yamm.imagevideo.<catalog>` and
  `yamm.imagevideo.slideshow.<catalog>`).
* **Transition** (with seconds per image only): cross-fade ("Überblenden", the default,
  0.1–2 s, in a slideshow from 0.2 s, default 0.6 s, at most half the time of an image, so
  images need at least 0.2 s; the dialog says when it is shortened or becomes a cut) or cut ("Schnitt"). A fade takes its frames from the end of the image's time,
  so the length stays the same, and it starts and ends gently (smoothstep). Cross-fading
  videos run at 30 fps (every frame stands for two refreshes of a 60 Hz screen; 24 fps
  judders there) and without B-frames (they interpolate a fade in stairs), cut ones at
  2 fps (10 fps for times that are not whole or half seconds). Encoding at 30 fps takes about as long as the video plays (1080p); for a
  slideshow a size of 1080 is plenty and plays more easily than photos at full size (up
  to 3840 px).
* **Flowing order** ("fließend", for photo series, up to 3000 images): similar images
  follow each other, from the image vectors of the duplicate analysis (CNN) or, where more
  images have them, of the search by content (SigLIP), never mixed. The first image by
  name stays first; a nearest-neighbour path is shortened by 2-opt for up to 3 s. Images
  without a vector come last in name order, and the dialog says how many. Needs numpy (in
  the `video` extra); the order is cached until vectors are added.
* **Sorting by hand** ("von Hand", up to 200 images): a list with thumbnails starting from
  the order chosen before; ▲▼ or dragging moves an image. It is not remembered.
* The dialog follows the job; "Im Hintergrund" closes it and the job goes on (queue
  "Bildvideos" in the job overview), "Abbrechen" stops it. Once done, "▶ Ansehen" plays
  the video in a lightbox.
* In a sequence, images of another shape are fitted whole on black; smaller ones are scaled up to the
  video's size. PSD, TIFF and RAW images are read through their display copy, a RAW+JPEG
  pair through its JPEG; the EXIF orientation is applied, transparency becomes black, an
  animated GIF gives its first frame. An image that cannot be read repeats the frame
  before it and is named in the job's result.
* The video is H.264 (`yuv420p`, CRF 23, `veryfast`, no sound, `faststart`), written to
  `<name>.mp4.part` frame by frame and renamed when complete (nothing stays behind on
  cancelling or an error). It is `<first>_video.mp4` (or the given name; a number is added
  when taken) next to the first image, below the upscaler's output folder when the catalog
  protects its files, and becomes a catalog video a browser plays as it is. The images
  stay as they are.
* API: `POST /api/image-video/preview` (`image_ids`, `fps` or `seconds_per_image`, `repeat`, `pingpong`, `order`
  = `name`|`flow`|`grid`|`date`|`manual`, `reverse`, `size` = `first`|`720`|`1080`|`2160`,
  `transition` = `cut`|`fade`, `fade_seconds`) returns `images`, `frames`, `seconds`,
  `skipped`, `first`, `unordered` (images without a vector in the flowing order) and, up
  to 200 images, the usable `ids` in the video's order; `POST /api/image-video` (the same plus `name`, `inherit`) starts the
  job (`GET /{job_id}`, `POST /{job_id}/cancel`). Limits: 10 000 images, 180 000 frames
  (422 above). The queue is not stored: a restart drops a running video.

### Thumbnail cache

`<CacheDir>/thumbnails/` holds one folder per catalog, the files named by image id and
size, plus the folder view's thumbnails with the file's path mirrored:

```
var/cache/thumbnails/yamm_privat/12/12345_256.webp     image 12345 (folders of 1000 ids)
var/cache/thumbnails/_folders/pics/2025/a.jpg_256.webp  folder view: /pics/2025/a.jpg
```

A thumbnail carries the modification time of the file it shows and is valid while both
match, so a changed or replaced file (also an older copy, or an image switched to its
upscaled file) is rendered again in place. Thumbnails go with what they belong to:
removing or deleting images drops theirs, deleting a catalog, `yamm-reset` and
`yamm-restore` drop the catalog's folder (`yamm-reset --cache` empties the whole cache),
the maintenance job deletes thumbnails of images that left the catalog otherwise and of
vanished files of the folder view, and the server removes folders of deleted catalogs
and the flat files of the old layout at start. Deleting the cache by hand is always
safe: the next check renders it again.

Missing images are hidden by default; the filter bar offers "fehlende zeigen" / "nur
fehlende" (tiles show the Darktable path), the header shows "N Bilder fehlen" and links
`/api/catalog/missing.txt`: the Darktable paths, one per line, to remove them there.

### Large files

To find files worth deleting (`specs/dateigroesse.md`): the order **Größte** in the filter
bar shows the largest files first, "Datei ▾" → **Größe** limits them (von–bis, in MB or
with a unit: `500 KB`, `1,5 GB`), together with every other filter, e.g. only videos. The
line above the grid shows the size of all files the filter shows. The catalog starts at
unrated images: set the stars to "ab" 0 to see all of them. A stacked series counts with
the image shown; "Serien einzeln" shows them all.

The size is stored (`catalog_images.file_size`: run `yamm-initdb`). A job ("Dateigrößen
einlesen", `size-check`) measures the images imported before when their catalog is opened;
until it is done the sum reads "mind. …". Changes made outside YAMM are noticed by
"Katalog prüfen". The JPEG of a RAW+JPEG pair and the original of an upscaled image are not
counted. API: `size_from`, `size_to` (bytes), `order=size`; pages carry `total_size`.

### Damaged files

Decoding a file for its thumbnail (maintenance job or the first tile request) also tells
whether it is damaged; `catalog_images.file_damage` keeps the result, `file_error`
Pillow's message:

| `file_damage` | meaning | shown as |
| --- | --- | --- |
| `truncated` | the file ends too early (aborted copy); Pillow reads it only in its tolerant mode | thumbnail with a grey part and "⚠ beschädigt" |
| `unreadable` | Pillow cannot read the file at all | tile "Datei nicht lesbar" with the error |

The header shows "N beschädigt" (click: only those images), the filter bar offers "nur
beschädigte" under "Datei ▾" and the lightbox explains the damage. What to do is decided
per image: keep it, delete it (trash folder with sidecars), remove it from the catalog,
or replace the file outside YAMM with an intact one: the next check decodes the new
file (new modification time, new thumbnails) and removes the mark. Unreadable files are
decoded again by every check; a truncated file keeps its mark until it changes.

Truncated JPEG and PNG files can be **repaired** (selection → Dateien → "✚ Reparieren",
`POST /api/files/repair`, job `file-repair`, spec `specs/reparieren.md`): the readable
part is written as a complete file under the same name, the old file goes into the trash
folder (sidecars stay), the mark goes and the notes get a line about the repair. Two
modes: **Zuschneiden** cuts away the filled strip at the bottom (the image gets smaller;
not possible for progressive JPEGs, which show the whole image blurred instead of a
strip) and **Nur neu schreiben** keeps the size and the grey (JPEG) or black (PNG) part.
EXIF, ICC profile, XMP and PNG text chunks (a prompt) are carried over; a cropped image's
embeddings are computed anew. The missing data does not come back: an intact copy from
the source is always better. Refused with file protection and while upscales run.

The similar-image analysis and duplicate scans leave unreadable files out (they no longer
count as "not analysed") and encode truncated ones in tolerant mode; upscaling refuses
unreadable files by name.

### Duplicates

The **Duplikate** tab (module `duplicate_finder`, router `/api/duplicates`, hosted by the
thumbnail viewer) compares the catalog images a filter selects: folders (all, one or
several, optionally without sub-folders) and tags (AND/OR, incl. sub-tags) in the left
column, everything else
(rating, colour labels, rejected, date, camera, lens, text, prompt) in the same filter bar
as the catalog; "zurücksetzen" clears it. Rejected images are left out unless the
filter includes them. Folders outside the catalog are added in the *Ordner* tab first.
A click on a folder's name scans only that folder; its checkbox adds further folders, whose
images are then compared with each other (e.g. a download folder against the archive);
"Alle Ordner" clears the choice. Like in the catalog, ▼/▶ fold the folder and tag lists
away (remembered per browser). The API takes them as `folders` in the filter (any of
them, each with its sub-folders while `recursive`).
Switching to the tab takes over the folder, series, album, artists or works chosen in the
catalog (not the rest of its filter) once that choice changed since the tab last took it;
otherwise the choice made in the tab stays.

* **Vergleichen nach**: *Bildinhalt* (default, the CNN scan below), *Dateiname* (files
  of the same name, ignoring case, in different folders) or *Dateiname ohne Endung*
  (also `a.jpg` with `a.png`). Comparing names needs no analysis and no `ml` extra; the
  groups look the same (largest image first), with the name in the heading. API: `match`
  = `content` | `name` | `stem` in `POST /api/duplicates/scan`.
* A scan encodes each image once with ResNet-50 (`layer3` + GeM pooling, 1024-d), stores
  the embeddings in PostgreSQL (pgvector) and groups duplicates via `imagededup`; the
  default threshold is 95 % similarity (cosine distance 0.05). Stored embeddings are
  reused, only new or changed files are analysed. The CNN is loaded on the first scan;
  without `--extra ml` the scan job fails with a hint, everything else works.
* While a scan runs, its banner shows the phase (loading the model, checking, analysing
  "x / y Bilder" with a progress bar and the remaining time, comparing) and an
  "Abbrechen" button. New embeddings are stored every 100 images, so a cancelled or
  interrupted scan (server restart) keeps them and the next scan continues from there.
* **Automatic analysis:** after every check job (so after each import) an analysis job
  encodes the catalog images without a current embedding, on the duplicate finder's own
  queue (imports and exports never wait for it); nothing is compared. It needs
  `--extra ml` (otherwise it is skipped silently) and is switched off with
  `<Duplicates> AutoAnalyse Off`. Its banner in the tab shows the same progress and
  "Abbrechen"; "N fehlende analysieren" next to "Scannen" starts it by hand.
  `uv run yamm-analyse [--catalog C]` does the same in a terminal (e.g. the first run over
  a large catalog; Ctrl+C keeps what was stored).
* **From thumbnails** (`<Duplicates> FromThumbnails On`, the default): analysis and scans
  read each catalog image's cached thumbnail (256 px, rendered if missing, as the check
  job does) instead of the file. The CNN works on 224 px anyway; big or odd originals
  are not decoded again, which is faster and spares memory. These embeddings are stored
  as model `resnet50_layer3_gem@thumb256`: a thumbnail's embedding lies about 0.03 from
  its file's (the duplicate threshold is 0.05), so the two kinds are never compared and
  switching the option analyses every image once more. `yamm-analyse --originals` reads
  the files for one run.
* Each group is sorted best-to-keep first (most pixels, then largest file). "Alle außer
  bester markieren" and "N löschen" delete the marked copies like the catalog's delete:
  files with their XMP and prompt sidecars into `TrashDir`, out of the catalog.
* **"⧉ Vergleichen"** on a group (its best four) or **"⧉ Markierte vergleichen"** (2–4
  marked images) opens the catalog's compare view: images side by side, the active one
  rated, labelled or rejected with `0`–`5` / `R` / `F1`–`F5`.
* **Variants** (`specs/varianten.md`): images that look alike on purpose (a series, other
  seeds, a bracketing) are marked as variants of each other, and the scan (by content)
  no longer pairs them; each of them is still found together with a real copy elsewhere.
  Two ways: a **variant folder** (all images in it and below, also later ones; "≠ Keine
  Duplikate untereinander" in the folder view or the catalog's "📁 Ordner ▾" menu, listed
  in the catalog dialog's tab *Ordner*, stored per catalog as `variant_dirs`, follows
  moves) or a **variant group** of single images ("≠ Keine Duplikate" on a result group,
  "≠ Markierte sind Varianten", or "≠ Varianten" / "≠ aufheben" in the catalog's
  selection bar; table `catalog_variants`, migration `variants`, run `yamm-initdb`). The
  result names the pairs left out ("n Variantenpaare übergangen"). "nur Varianten" under
  "Prompt ▾" ("Datei ▾" in catalogs without prompts) shows the images of both ways (`variants=true`); the badge "≠ n" of a tile
  opens its group (`variant_group=<id>`), the ✕ of its chip brings the filter back. Comparing by name,
  "≈ Ähnliche" and the search by content are not affected. API: `POST
  /api/duplicates/variants` and `/variants/remove` with `image_ids`, `variant_dirs` in
  `PATCH /api/catalogs/{database}`.
* **"Im Katalog zeigen →"** shows exactly the files of a group in the catalog (chip
  "Duplikatgruppe") to rate, tag or reject them; "≈ Ähnliche im Katalog" on a tile starts
  the similarity search.
* **"⧉ Duplikate prüfen"** in the ⚙ menu of the catalog view opens the tab with the catalog's current
  filter preset.

### Series

Burst shots of a camera and batches of AI images differ only slightly. A **series**
(`catalog_series`, module `thumbnail_viewer.series`, router `/api/catalog/series`)
groups them: the grid shows a series as one stack with its cover image and the number
of images ("▤ 12"); a click on the number opens the series (all its images in series
order, the cover marked "★", banner with "Umbenennen", "Serie auflösen" and "← Zurück").
"▤ Serien gestapelt" above the grid switches the stacks off; while it is on, a series
whose cover does not match the filter shows its first matching image. Every image
belongs to at most one series; a series left with one image is dissolved.

* **By hand:** select images, "Ordnen ▾" → "▤ Als Serie" (they leave their old series),
  "Aus Serie lösen", and in an opened series "★ Als Titelbild". To tag or rate a whole
  series, open it and select all its images.
* **"▤ Serien erkennen"** in the ⚙ menu of the catalog view (or the Serien tab) looks at the filtered images that are in no
  series and proposes series (nothing changes before "N Serien anlegen"):
  * *Serienbilder:* same camera and folder, at most 2 s between two shots (capture
    time, seconds only);
  * *KI-Batch:* same prompt text, model and size, at most 5 min between two images
    (prompt creation time); ordered by time, then seed;
  * *KI-Variation:* same seed and model with a changed prompt, same time limit;
  * *Ähnliche Bilder:* no camera and no prompt: same folder, close in time and in look.
  The checkbox before "KI: höchstens … min Abstand" switches the time limit of AI
  series (and similar images) off: then all images of a prompt or seed form one series,
  however far apart they were generated. "ab N Bildern" (default 3, at least 2) leaves out
  shorter series.
  "Bildinhalt vergleichen" (default ≥ 90 % similarity) uses the stored embeddings of
  the automatic analysis to split a burst where the picture changes. The best rated
  image that is not rejected becomes the cover.
* **Darktable groups** of newly imported images become series (the group leader is the
  cover); Darktable itself is only read.
* **Duplicates:** with "▤ Serien gestapelt" (the default) a duplicate scan compares only
  one image per series, so nearly equal shots of a series are no duplicates, while a copy
  of the series elsewhere is still found. "⧉ Duplikate prüfen" (⚙ menu) in an opened series
  compares its images with each other.

### Slideshow

Catalog images in full screen, advancing by themselves (`specs/diashow.md`), for looking
at them (also on a second screen or a TV's browser) and for sorting them out quickly:

* **Start:** "▶ Diashow" at the right of the image count plays every image of the filter,
  not only the loaded tiles, in the filter's sort order (by their ids,
  `POST /api/catalog/images/ids?order=…`; a similarity or content ranking plays its
  loaded hits). "▶" in the selection bar plays only the
  selection, in the order of the grid (a stack with all its images in series order,
  where the stack is). `S` in the lightbox plays the same images from the shown one on.
  A ▶ next to a collection (on hover, in its saved sort order; an album in its own) and on every card of the
  "Serien" tab (in series order) plays that filter.
  **Shift+click** (or Shift+S) opens the settings first; a plain click uses the last ones.
* **Address:** `…/#slideshow?collection=<id>` (optionally `&shuffle=1&seconds=8`) starts
  a collection's show when the page loads, e.g. in a second window or on a TV; the
  collection's ▶ names its id in the tooltip. Esc returns to the normal view. Without a
  click the browser refuses full screen: press `F` then.
* **What runs:** never rejected images (whatever the filter or selection says), PDFs or
  missing files. Images are fetched in blocks of 100 while the show runs; the next two are
  decoded in advance, and one that does not load within 10 s is skipped. PSD and TIFF
  show their display copy.
* **Keys:** Space pause, ← → previous/next, Home/End first/last, `+`/`−` display time
  (2, 3, 4, 6, 8, 10, 15, 20, 30, 60 s), `I` overlay off / short (position and stars for
  3 s) / full (title, description, date, folder), `M` mixed from the shown image on,
  `F` full screen, Esc end. `0`–`5`, `R` and `F1`–`F5` rate, reject and label the shown
  image right away; a rejected image leaves the show (undo it in the grid), and the
  tiles show the changes when the show ends. Moving the mouse shows the controls (‹ ❚❚ ›,
  display time, mixing, full screen, ✕) for 2 s; on touch screens swiping pages and a
  tap shows them.
* **Videos** play to their end (default), at most a set time (counted from when they
  play), or are skipped; muted by default. A video the browser cannot play leaves the
  show (no conversion offered there).
* **Settings** (start dialog): display time, cut or cross-fade (0.2–2 s; reduced motion
  in the system means cut), whole image or filling the screen, order, endless, overlay,
  videos, muted, full screen at the start. They are kept per catalog in the browser
  (`localStorage` key `yamm.slideshow.<database>`), not in the database, so a TV and a
  desk may differ. A show over a **collection** offers "Einstellungen bei dieser Sammlung
  speichern": the settings are then kept in the catalog (`catalog_collections.slideshow`)
  and come before the browser's, in every browser and for the address; unticking it
  brings the browser's back. What the keys change during such a show (display time,
  mixing, overlay) is for that show only. An album without settings of its own is not
  mixed, whatever the browser remembers. The screen stays on while the show runs (Wake Lock, where the browser
  offers it); a hidden tab pauses it.

### Similar images

**"≈ Ähnliche Bilder"** (full-size view, or "≈ Ähnliche" in the bottom bar with one image
selected) shows the visually similar catalog images, nearest first with their similarity
on the tile; the slider next to the "≈ Ähnlich zu …" chip sets the threshold (default
85 %). It only reads the stored embeddings (SQL cosine distance, no ML libraries), which
the automatic analysis computes for new images after each import: an image not analysed
yet offers "Ordner auf Duplikate scannen →", which opens the *Duplikate* tab with its
folder preset.

### Semantic search (search by content)

Module `semantic_search` finds catalog images by a description of their content
("Frau im roten Kleid am Strand"). It encodes images and texts with SigLIP 2
(`google/siglip2-base-patch16-224`, multilingual, 768-d) into one vector space; the image
vectors are stored per catalog image in `image_clip_embeddings` (pgvector, HNSW index),
deleted together with the image.

**Searching:** the field *Bildinhalt* in the filter bar (shown when the server has the
`clip` extra) ranks the filtered images by their distance to the text: the other filters
still apply, the nearest images come first and further pages load on scrolling ("Mehr
laden"); the sort order is off meanwhile, "alle geladenen" selects the images loaded so far.
The first search loads the model (a few seconds), later ones take well under a second.
There is no distance threshold: SigLIP's text-to-image distances lie close together (~0.9)
and differ between queries, so the ranking counts, not the number.

**Similar content:** "◈ Ähnlicher Inhalt" in the selection bar (one image selected) ranks
the filtered images by the likeness of their content to that image, using its stored
vector (no model needed). Unlike "≈ Ähnliche" (ResNet-50, looks alike: same picture,
crop or edit) it finds the same motif in other pictures; the filters stay, the chip
"◈ Inhalt wie …" ends it.

**Tag suggestions:** with images selected, the selection bar offers tags ("+ Strand",
a click adds it) from these sources (the first two based on the stored vectors; the prompt ❝
and the image model ◆ are described under Prompts and the captioner):

* *similar images* – the tags of the 24 nearest analysed images that carry tags (other
  files only), weighted by their closeness; a tag is offered when it carries at least
  30 % of that weight and occurs at least twice. This learns the catalog's own tagging,
  including tags no picture shows (people, places, events); no model needed.
* *content* (◈) – SigLIP compares the tag names (the last level, e.g. `Strand` of
  `Natur|Strand`) with the image. Its raw probabilities are tiny for single words, so
  each tag counts by how much better the image matches it than a sample of 1000 catalog
  images does (z-score ≥ 2, at most five tags; needs 50 analysed images). The tag
  vectors are cached while the server runs.
* *file name* (#) – in catalogs of type "Digital Art" and "Gemischt" (feature
  `name_tags`): the tag's name or a synonym is written in the file name as whole words
  (`final_fantasy_vii_tifa_lockhart_ff7.jpg`: `Final Fantasy`, `Final Fantasy|tifa
  lockhart`). Camel case is split, a number or hash glued to a word cut off
  (`TifaLockhart01`), the longest name wins at each place (`rachel amber`, not also
  `rachel`); single words need three letters. Works for images not analysed too; a
  selection needs it in 30 % of its file names. Ranked right after similar images.

Darktable's `darktable|…` tags are never offered, nor tags all selected images have
(also through a sub-tag) or a parent next to its offered sub-tag. A selection counts with
its first 20 images; images not analysed yet get no suggestions.

**Tagging many images at once:** "◈ Tags vorschlagen" in the selection bar (two or more
images, also "alle gefilterten") makes the suggestions for **each image on its own**, by
the same rules as for a single image, in chunks of 200 (with progress). The dialog groups
them by tag (most images first, with the mean share of similar images and how many match
by content ◈); nothing is ticked at first. Ticked tags go to their images; "Bilder ▾"
shows them, a click leaves one out. Images not analysed yet are counted and get nothing.

**Analysis in the UI:** the banner of a search by content names how many catalog images are
analysed (only those can be found) and offers "N fehlende analysieren"; the analysis then
runs in the background with progress and can be cancelled (stored vectors are kept), the
results update when it is done.

**API:** `GET /api/catalog/images/semantic` with `q=<text>` or `like=<image id>` (its own
file is left out), the filter parameters of `/api/catalog/images`, `offset` and `limit`
(default 200, at most 500); `total` counts the analysed images matching the filter. 503
without the extra or when the model cannot be loaded (only for `q`). `/api/search/stats`
(analysed, still to analyse, model), `POST /api/search/analyse`, `/api/search/jobs[/{id}]`
and `POST /api/search/jobs/{id}/cancel` follow the analysis. `POST
/api/search/tag-suggestions` (`{"image_ids": [...]}`) returns the suggestions with
`similar` (share), `content` (z-score), `vlm`, `prompt` and `file` (the words found in the
file name); without the model only similar images count.
`POST /api/search/tag-suggestions/per-image` (at most 200 ids) returns them per analysed
image (`{"images": {"<id>": [...]}, "content": …}`); one query asks the neighbours of all
images (a lateral index scan each), the tag names are encoded once.

* Needs `uv sync --extra clip` (CPU-only torch + transformers). The weights (~1.5 GB) are
  downloaded on first use into `<CacheDir>/huggingface` (`<Search> ModelDir`).
* **Automatic analysis:** after every check job (so after each import), like the
  similar-image analysis and on the same queue (one CPU-heavy analysis after the other);
  skipped silently without the extra, switched off with `<Search> AutoAnalyse Off`.
* `uv run yamm-analyse --clip` analyses for both searches, `--clip-only` only for this
  one (e.g. the first run over a large catalog; Ctrl+C keeps what was stored).
* It always reads the cached thumbnails (256 px, rendered if missing): the model works
  on 224 px. A file is encoded once, its vector stored for each of its Darktable
  versions; it is encoded again when the file changes or `<Search> Model` names another
  model (which must yield 768 features). `<Search> BatchSize` (default 16) images are
  encoded together.
* `yamm-reset` always deletes these embeddings (they belong to the catalog images);
  backups without embeddings leave them out like the CNN embeddings.

### Titles and descriptions by an image model (captioner)

"✎ Beschreiben (KI)" under "Bearbeiten ▾" of the selection bar lets a small vision-language
model look at each selected image and write a short **title** and one or two sentences of
**description** into the catalog fields (and from there into the XMP and JSON exports).
Only catalogs of type "KI-Bilder" and "Gemischt" offer the model: for "Digital Art" and
"Fotografie" it is too weak (without a prompt it writes no useful description), so there
everything of it is hidden (describing, its tag proposals, topic names, prompt conversion):

* The dialog chooses the fields, whether existing texts are **overwritten** (off: only
  empty fields are filled, images without one are skipped without loading the model) and
  whether a linked **prompt** is handed over as a hint (generated images; the model is
  told to describe what is shown, a wrong prompt does not mislead it).
* It runs in the background on a **queue of its own** (a run over thousands of images
  takes hours and must not hold up the analyses after imports), one image after the
  other, each committed on its own. The banner shows progress, the remaining time, the
  last title with its thumbnail (the grid updates as images are done) and can cancel;
  written texts stay. An interrupted run continues after a restart where it stopped.
* Default model **Qwen3-VL 2B Instruct** (`<Captions> Model`, any Hugging Face
  `image-text-to-text` chat model): German or English (`Language de|en`), the image
  handed over at most 448 px (`ImageSize`; larger sees more detail, much slower), up to
  160 tokens (`MaxTokens`), weights in `bfloat16` (`DType`; as fast as `float32` on the
  CPU with half the memory, ~4.5 GB). About **20 s per image** on a laptop CPU (12
  threads), 1–2 s on the GPU of the upscale agent (see *Upscaler*, "Image model on the
  GPU"); loading takes seconds once downloaded (~4.3 GB into `<CacheDir>/huggingface`,
  `ModelDir`). The model is released when the run ends. Every model call logs its time,
  tokens, busy cores and kernel share (`model call (…)`); a call where the CPU barely
  gets on (over 30 s, a quarter of the CPU time in the kernel or fewer than half of
  torch's threads busy; seen when the WSL VM got too little CPU time) is a warning.
* Needs the `clip` extra (in the Docker image); without it the button is hidden.
  API: `GET /api/captions/status`, `POST /api/captions/jobs` (`image_ids`, `fields`,
  `overwrite`, `use_prompt`), `/api/captions/jobs[/{id}]`, `POST
  /api/captions/jobs/{id}/cancel`.

#### Converting prompts for other generators

The prompt panel of an image with a prompt (lightbox) has the buttons **Umwandeln für
SDXL / Midjourney / Flux**. The same model rewrites the prompt for that generator and the
result is saved as a **proposal beside the image** (one per image and generator; converting
again replaces it). The sidecar and the original prompt are never changed; "✕ Verwerfen"
discards a proposal.

* Mechanical parts are code, only the wording is the model's (`specs/prompt-konvertierung.md`).
  **SDXL**: a prompt that is keywords already is only tidied (no model, instant) and keeps
  its weights, LoRA tags, `BREAK` and variant groups; a prompt in sentences is rewritten as
  keywords, phrases that survive get their weight back and LoRA tags are appended again.
  The negative prompt stays a field of its own, with its weights. **Midjourney**:
  descriptive phrases plus `--ar W:H` (from the image size, snapped to common ratios) and
  `--no` (from the negative prompt). **Flux**: sentences, no negative prompt.
* Passages the original repeats (copied twice) are dropped before converting, the first
  place stays ("Wiederholung entfernt (N Wörter)").
* In every target variant groups `{a|b}` and wildcards `__name__` stay word for word;
  Midjourney parameters of the original become ratio, negative prompt and seed.
* SDXL proposals count their CLIP tokens (tokenizer of CLIP ViT-L/14, downloaded on the
  first SDXL conversion; estimated without it): a prompt of 76–150 tokens gets `BREAK`
  after the first 75, a longer one a note. They also propose an SDXL size and generator
  values (CFG 6, 30 steps, `DPM++ 2M Karras`, unless the original was made for SDXL).
* SDXL asks the model for comma-separated keywords of at most 60 words. A prompt of more
  than 60 words is converted in sections (one short model call each) and joined, at most 75
  words, evenly from all sections. Code tidies the answers: it splits sentences and run-on
  items, drops repetitions and weights the model invented.
* Items sharing no word with the original are invented (a small model pads short prompts
  with them) and left out; the notes name them ("Erfundenes entfernt: …"). Not when the
  model sees the image or translated the prompt. A prompt of at most 25 words of which the
  answer loses too much keeps its own wording, split into items.
  `<Captions> ConvertCandidates` (default 1) lets it write more answers (each costs a model
  call): the one kept keeps at least half of the original's content words and fits the
  image best by its SigLIP vector. `<Captions> ConvertWithImage On` also shows the model
  the image (off by default: a probe found no better texts at twice the time).
  `<Captions> ConvertExamples 2` shows it up to two well-rated keyword prompts of the
  catalog (at most 75 tokens, nearest by SigLIP) as style examples for SDXL (off by
  default until a probe shows a gain).
* An answer with flaws (SDXL: no commas, sentences instead of keywords, more than 75
  words; any target: less than half of the content kept, for very long SDXL originals
  accordingly less) is drawn once more with an
  instruction naming them; the proposal shows flaws that remain ("Mängel: …") or a mark
  "neu gezogen".
* The notes name what the target cannot express ("Entfällt: …"), content words the
  proposal lost ("Fehlt: …") and changed generator values ("Für SDXL: CFG 3,5 → 6").
* A 2B model on the CPU can drop or invent details of long prompts and needs minutes per
  answer: read the proposal before using it. `<Captions> RewriteTokens` (default 320)
  limits the answer.
* API: `POST /api/captions/prompts` (`image_id`, `targets`), `GET /api/captions/prompts/{job}`,
  `GET /api/prompts/suggestions?image_id=`, `DELETE /api/prompts/suggestions/{id}`.

#### Tag proposals by the image model

The same dialog has **Tags vorschlagen**: for each selected image the model gets the
catalog's 150 most used tags (Darktable's own left out; tags the image has are not
offered) and names those that fit, at most six, only from that list. The choices are
stored as **proposals** (`tag_proposals`; a new run replaces an image's old ones, "Vorhandene
überschreiben" off keeps images that have proposals) and appear among the tag suggestions
marked **◆** (selection bar chips and the review dialog, also for images not analysed for
the search by content). Nothing becomes a tag without a click. Same queue, banner and
model as the captions (about 20 s per image). API: `POST /api/captions/tags`
(`image_ids`, `overwrite`); the suggestions carry `vlm: true`.

### Topics (clusters by content)

The **Themen** tab (shown with the search by content) groups the analysed images by what
they show: spherical k-means on the SigLIP vectors, about √(n/2) topics (4 to 60; the number
can be set, 2 to 200), topics of fewer than 3 images are dropped. Each topic is a card with
its most typical image, a name from the tags at least 30 % of its images share (`Thema N`
without) and its size; a click shows its images in the catalog (filter chip "◍ Thema",
`GET /api/catalog/images?cluster=`). **Neu berechnen** replaces all topics (seconds to a
minute for a big catalog; new images join only then, the date of the last run is shown).
Nothing but the topics is changed. **Grundlage** chooses the images that are grouped: all,
only untagged ones (to find topics worth a tag), those from a number of stars on, or the
current catalog filter; rejected images take part only if the catalog filter shows them,
missing files never. With fewer than 3 images the old topics stay. Tags and ratings do not
influence the grouping itself: weighing in the tags was tried on the real catalogs and did
not sort the untagged images any better. API: `GET`/`POST /api/search/clusters` (`count`,
`filter`).

**✨ Namen vorschlagen** finds names for the topics that are only numbered (`Thema N`). The
image model of the captions (`clip` extra) sees six typical images of a topic side by side
and names up to four short titles in the language of `<Captions> Language`; SigLIP puts the
one first that sets the topic apart from the others. The titles are **suggestions** below
the card: a click takes one over, "✓ Alle Vorschläge übernehmen" the best one of every
topic, ✕ discards them. A name taken over counts as given by hand, so a rebuild keeps it for
the topic with mostly the same images; a rebuild drops suggestions not taken over. The job
runs on the queue of the image model (about 50 s per topic on a laptop CPU), can be
cancelled and continues with the topics still without suggestions when started again. A 2B
model is wrong now and then: look before taking all over. Run `yamm-initdb` after the
update (`image_clusters.suggestions`; the container does it at its start). API: `POST
/api/captions/topics` (`cluster_ids`, default: all without a name), `GET
/api/captions/topics`, `POST /api/search/clusters/adopt-suggestions`, `DELETE
/api/search/clusters/{id}/suggestions`.

### Tags from file and folder names (`specs/namen.md`)

The **Namen** tab (module `name_tagger`, catalog types "Digital Art" and "Gemischt") turns
artists, series and characters in paths into tags. You approve names, not images:

1. **Ordnerregeln** say what the folders below a folder are named after, level by level:
   `…/artists` → artist; `…/anime` → nothing, series, character for
   `…/anime/A-E/borderlands/maya`. A level "Serie oder Person" is for folders where
   both lie side by side (`…/artists/aki/tifa` next to `…/artists/aki/overwatch/mercy`): a
   folder there is the known series or character of that name (a character also by the
   start of its name, `tifa`), and proposes no new names. Folders called `artists` and folders
   of series known from the tags are suggested.
2. **Namen suchen** lists the names of these folders and of the existing tags, with the tag
   each one gives (`artist|<name>`, `<series>`, `<series>|<character>`; existing tags are
   recognised, similar ones marked), how many images it matches, how many of them outside its
   own folder, and how often it occurs without counting.
3. **Eindeutige auswählen** and **Freigeben** give the tags to all images; the marked ones are
   worth a look first (a click on a name shows examples and lets you change kind, spellings,
   series and tag, or merge two names).

Only whole words count, whatever separates them (a number or hash glued to a name is cut off:
`yagskie6f42387d…`), and the longest name wins (`rachel amber` is
not `rachel`). A single word that is a character counts only next to its series; "überall
zählen" changes that per name. An ignored name keeps shorter ones away: ignoring "autodesk
maya" stops "maya" there. New images get the tags of the approved names after their import,
new names wait in the list. Tags given this way say so in their tooltip; one removed by hand
does not come back, and **Zurücknehmen** removes all a name gave while those given by hand
stay. **Vergessen** drops proposed and ignored names, e.g. after a wrong folder rule; the next
search proposes what it still finds. Strg+Z does not cover them. Run `yamm-initdb` after the update (the container does it at
its start). API: `/api/names` (`/rules`, `/scan`, `/approve`, `/ignore`, `/reset`, `/forget`,
`/{id}`, `/{id}/merge`, `/{id}/examples`).

### Taste profile and series outliers

Both work on the SigLIP vectors (analysed images, `clip` extra) and change nothing.

* **♥ Geschmacksprofil …** in the ⚙ menu (catalog view): a logistic regression learns from
  images rated 4+ stars (liked) and rejected ones, at least 30 of each, and scores the
  unrated images. The dialog names how many are **probable favourites** (≥ 80 %) and
  **probable rejects** (≤ 20 %) and shows them in the catalog (the 1000 most certain).
  The quality (accuracy and AUC on every fifth example held out) is shown; trust it
  only when it is high. API: `GET /api/search/taste`.
* **Ausreißer suchen** in the banner of an opened series: images whose content is far
  from the series' centre (robust z-score ≥ 3 and cosine distance ≥ 0.15, series of
  at least 4 analysed images) are selected, "Aus Serie lösen" takes them out. API:
  `GET /api/search/series/{id}/outliers`.

### Status page

**"🩺 Status …"** in the ⚙ menu (`GET /api/status`; `/api/health` stays the plain liveness
probe of the container) lists what YAMM depends on, each with a level (ok, hint, error;
"not set up" for the upscale agent or watched folders you do not use):

* the database (answer time, schema revision, newer than this YAMM is an error),
* the newest backup (age against the schedule, failed last backup, tested or not),
* the catalog's last database maintenance (a hint when it failed or is overdue by a day),
* the size of this catalog and of all catalogs together; "Details" lists each catalog and
  this catalog's tables with their indexes and estimated rows, largest first (as
  `yamm-db status` does),
* the upscale agent (`<Upscaler> AgentUrl`: reachable and ready),
* background jobs (running now, failed within 24 h),
* watched folders whose last check failed,
* catalog files missing or damaged according to the last file check,
* the number of tags and the names of those without images (never a warning),
* free space of the thumbnail cache, the trash and the backup folder (a hint below 5 GB or
  5 %, an error below 1 GB).

The ⚙ button gets an amber dot for a hint and a red one for an error; the page is checked
again every five minutes and by "Neu prüfen".

### Background jobs

The **⟳ button in the header** shows how many jobs are queued or running (with the share
done of the running one, the tooltip names it) and opens the overview of all background
jobs of the catalog, whatever their queue: catalog jobs (imports, checks, exports,
moving, splitting, PSD → JPEG, hotfolder, backups), upscaling, video copies, GIF joins,
videos from images, the analyses for duplicates and the search by content, the image model, and the
database maintenance of every catalog (queue "Wartung"). The same
overview opens directly at `…/#jobs` (a bookmark) and from "Details …" in the status page.

* **Aktiv**: each job with its queue, since when it runs, a progress bar with
  `done / total`, the share, the remaining time (the job's own estimate, else extrapolated
  from the share done), its step and the file it works on; queued jobs say how many come
  first. Cancellable jobs have "Abbrechen": the folder import (also next to "In Katalog
  aufnehmen" while it runs), the prompt import, "Katalog prüfen", the XMP export, duplicate
  scans, analyses, video copies, GIF joins and videos from images. Imports, the check and the export stop
  after the block they are working on (the folder import commits every 200 images, the
  prompt import every folder; the folder import also while it walks the folders and reads
  their prompts); what is done stays, and a cancelled job is not resumed
  after a restart. The Darktable import (one transaction) and file moves cannot be
  cancelled.
* **🗑** takes any job out of the list and deletes it from the database. A queued job
  then never starts; a running one is stopped at once as well (after a confirmation),
  like on a server stop: what it committed so far stays, the step in progress may be left
  half done (an open transaction is rolled back; work in an external program such as the
  upscaler may still finish in the background). "Abbrechen" is the clean way (after the
  current block), 🗑 the hard one, e.g. for an import that walks a huge folder. A removed
  job is not resumed after a restart.
* **Verlauf leeren** deletes all finished jobs, also the older ones only in the database.
  At every start finished jobs older than `<Jobs> KeepDays 30` (default; `0` keeps them)
  are deleted.
* **Zuletzt beendet**: the 20 newest finished jobs with their outcome, duration and
  error. "▸ Details" shows the job's parameters (folder, model …), its counters
  (imported, skipped, failed …) and the messages it collected.
* While the overview is open it refreshes every 1.5 s, the button every 3 s while jobs run
  (every 20 s otherwise). A red dot marks jobs that failed since the overview was last
  opened.
* API: `GET /api/jobs?finished=20` (`active`, `finished`; each job with `queue`,
  `position`, `seconds`, `done`, `total`, `fraction`, `current`, `phase`, `eta_seconds`
  and the raw `progress`/`result`), `POST /api/jobs/{id}/cancel` (409 for jobs that
  cannot be cancelled), `DELETE /api/jobs/{id}` (remove, 204), `DELETE /api/jobs`
  (finished jobs, `{"removed": n}`). The queues keep their own endpoints.

### Backups

Since YAMM owns all catalog data, the thumbnail viewer backs up the database itself:

* **"💾 Datenbank-Sicherung …"** in the ⚙ menu of the header (with "Gesichert vor …";
  the ⚙ gets an amber dot when the newest backup is older than twice the interval, a red
  one after a failure) opens the dialog: target folder (typed or chosen with
  "Durchsuchen …" in the server's file system, created if missing; default `var/backups`),
  schedule (off, every 6/12 h, daily, every 3 days, weekly), number of backups kept,
  whether the CNN embeddings are included (the largest part; without them a restore
  needs new duplicate scans), "Jetzt sichern" and the list of existing backups with the
  YAMM version that wrote each (⚠: made by a newer YAMM). The
  choice is stored in `var/backup.json`, so restoring an old backup does not change it.
* A backup is a catalog job running `pg_dump -Fc` **inside the PostgreSQL container**
  (`docker exec yamm-postgres`, the `pgvector/pgvector` image ships the client tools; from
  WSL `docker.exe` of Docker Desktop is used when `docker` does not work). The archive is
  streamed into `<database>-YYYY-MM-DD_HHMMSS.dump` (`yamm-…`, `yamm_privat-…`); next to
  it `….dump.json` names the YAMM version and the schema revision (Alembic, read with
  `psql`). Older backups beyond the number kept are deleted per catalog, with their JSON. The schedule backs up the catalog
  in use (the others do not change meanwhile); it is checked at server start and every
  10 minutes.
* `uv run yamm-backup [--catalog C | --all] [--dir D] [--no-embeddings]` does the same
  from the command line.
* **Is the backup usable?** Every new archive is read back with `pg_restore --list` right
  after the dump; one that cannot be read is deleted and the backup fails. The list in the
  dialog marks it **✓** (read). **"Prüfen"** (or `uv run yamm-restore --verify FILE`)
  goes further: it restores the archive into a scratch database
  (`<database>_verify_test`, dropped again), compares the schema revision with the one
  noted for the backup and counts the images; the catalog itself is not touched. A tested
  backup is marked **✓✓** (with the time in the tooltip).
* **Restore:** stop the server (native or container; `yamm-restore` checks the instance
  lock and names a running one), then `uv run yamm-restore var/backups/yamm-….dump`
  (`--list` shows the contents). It names the YAMM version and schema of the backup and
  compares the schema with the migrations of the installed YAMM: a backup of an older
  YAMM is migrated after restoring, one whose schema is unknown here (written by a newer
  YAMM) is refused until YAMM is updated (`--ignore-version` restores it anyway). Backups
  made before versions were stored count as older. It asks for confirmation, first backs
  up the current state, replaces the database in one transaction (`pg_restore --clean`)
  and applies newer migrations afterwards. The target is the catalog named in the archive's file name
  (`--catalog` chooses another one); the database of a deleted catalog is created again.
* **Reset:** with the server stopped, `uv run yamm-reset [--catalog C]` empties a catalog (images,
  tags, collections, metadata, removed-image list, prompts, upscale entries, jobs) after
  asking for the database name and writing a safety backup (`--no-backup` skips it, `-y`
  the question). The CNN embeddings are kept, since they belong to the files and take long
  to recompute; `--embeddings` deletes them too and recreates the whole schema. The
  catalog's thumbnails are deleted with it, `--cache` empties the whole thumbnail cache. Files (images, sidecars, trash, backups, upscale
  results) are never touched. A new Darktable import afterwards brings back images that
  had been removed from the catalog. The catalog keeps its name, colour and options. In
  the container:
  `docker compose --profile app stop yamm` and
  `docker compose --profile app run --rm yamm yamm-reset`.
* **Relocate:** when images move (another folder or drive, or the catalog on a computer
  that mounts them elsewhere), `uv run yamm-relocate OLD NEW [--catalog C]` rewrites the
  stored paths below `OLD` and keeps every rating, tag and edit: catalog images (incl.
  upscaled originals), removed images, prompts, CNN embeddings, upscale results, watched
  folders and the folder of saved collections. Thumbnails stay valid, files are not touched.
  It first shows what would move and how many files are found at the new place
  (`--dry-run` stops there and also works next to a running server), asks, writes a
  safety backup and needs the server stopped. Refused: overlapping folders, images that
  would take the path of another catalog image (the new folder was imported as well), and
  a move where no file is found below `NEW` (`--force`). Afterwards the `missing` flag of
  the moved images says whether their file was found. In the container:
  `docker compose --profile app stop yamm` and
  `docker compose --profile app run --rm yamm yamm-relocate /mnt/d/Bilder /daten/Bilder`.
* **Moving or renaming folders and images** (files and catalog together):
  `uv run yamm-relocate --move SOURCE... TARGET` works like `mv`: several sources, or one
  into an existing folder, go into `TARGET` under their names; a single source whose
  `TARGET` does not exist yet is moved or renamed to it. Example: create `daten/AI`, then
  `yamm-relocate --move daten/Fotos daten/Skizzen daten/AI` moves both folders into it.
  A folder moves with everything in it; an image file moves with its XMP and prompt
  sidecars (those another image of its folder shares stay) and keeps its name, since
  sidecars and prompts are found by name. Nothing is overwritten. Each folder or file is
  moved on disk, then its catalog paths like above; if the catalog refuses (e.g. an image
  of the same path is in the catalog already), it is moved back. Same procedure as above
  (shown first, `--dry-run`, asks, safety backup, server stopped); refused in a catalog
  with file protection. Moving a folder that is or holds a `<Media> Root` prints a reminder
  to change `Root` and the mount. Folders on another drive are copied, which takes a while.
  The folder view does the same with the server running (*Ordner*).
* `<Backup>` in the config sets the defaults, `Container` (empty: local
  `pg_dump`) and `Docker`.

### Background jobs

Imports (images and prompts), catalog checks, XMP exports, backups, upscaling, duplicate scans,
analyses and captioning run as background jobs, one at a time per queue. They are stored in the table `jobs`
(status, parameters,
progress and result as JSON; progress is saved every 2 s), so the job lists, progress
and results survive a server restart (finished ones for `<Jobs> KeepDays`, default 30).
Jobs that were queued or running when the server
stopped are resumed at the next start: an upscale batch and a captioning run continue with
the images that were not finished yet, imports, checks, exports, scans and analyses start over (existing thumbnails and
embeddings are reused, so that is cheap). An interrupted backup is marked failed; the
schedule makes a new one.

## License

YAMM is licensed under the [Apache License 2.0](LICENSE).
