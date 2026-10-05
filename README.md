# YetAnotherMediaManager (YAMM)

Mono-repo for media management tools (Python 3.14, FastAPI, PostgreSQL + pgvector, React/TypeScript).

## Layout

```
src/yamm/
├── shared/                 # DB engine/sessions, config parser, logging, file utils
└── apps/
    ├── prompt_manager/     # parse & store SDXL/VLM prompts (json_prompt_examples/)
    ├── darktable_manager/  # XMP sidecars & Darktable library DB
    ├── thumbnail_viewer/   # FastAPI + React thumbnail browser & tagging
    ├── upscaler/           # Upscayl / Vulkan CLI wrapper (subprocess, no PyTorch)
    └── duplicate_viewer/   # imagededup CNN features in pgvector, FastAPI + React UI
config/                     # example configs (Apache key-value / JSON)
tests/
```

## Setup

```bash
uv sync
uv sync --extra ml        # imagededup + CPU-only torch (duplicate_viewer)
cp config/yamm.example.conf config/yamm.conf
uv run pytest
uv run ruff format . && uv run ruff check .
```

## Database

PostgreSQL 18 with `pgvector` runs in Docker; the defaults match `<Database> Url` in
`config/yamm.example.conf` (`yamm:yamm@localhost:5432/yamm`).

```bash
cp .env.example .env      # optional: change user/password/port
docker compose up -d      # starts yamm-postgres, creates the vector extension on first start
docker compose ps         # wait for "healthy"
uv run yamm-initdb        # alembic upgrade head: pgvector extension + all tables (idempotent)
docker compose down       # stop (data persists in volume yamm_postgres-data)
docker compose down -v    # stop and delete all data
```

### Migrations (Alembic)

Migrations live in `src/yamm/migrations/versions/`; the URL comes from `config/yamm.conf`
(override with `YAMM_CONFIG=...`). After changing an ORM model:

```bash
uv run alembic revision --autogenerate -m "describe change"   # review the generated file!
uv run alembic upgrade head
uv run alembic check                                          # models == migrations?
```

New model modules must be listed in `MODEL_MODULES` in `src/yamm/initdb.py`.

## Duplicate Viewer

```bash
# configure <DuplicateViewer> Root ... in config/yamm.conf (only these folders are accessible)
(cd src/yamm/apps/duplicate_viewer/frontend && npm run build)   # once / after UI changes
uv run --extra ml yamm-duplicates                                # http://127.0.0.1:8002
```

A scan encodes every image once with ResNet-50 (`layer3` + GeM pooling, 1024-d), stores the
embeddings in PostgreSQL and groups duplicates via `imagededup`; the default threshold is
95 % similarity (cosine distance 0.05). "Ähnliche in DB suchen" queries pgvector directly.
Deleted files are moved to `TrashDir` (default `var/trash/<date>/`), never removed.

For UI development run `npm run dev` in the frontend folder (port 5174, `/api` is proxied).
