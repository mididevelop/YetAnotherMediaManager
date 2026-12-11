# YAMM (thumbnail viewer with prompts, duplicates and backups) as a container.
# Build: YAMM_VERSION=$(uv run yamm-version) docker compose --profile app build   |   see README "Docker".

# --- 1. frontend (React + Tailwind) --------------------------------------------------------
FROM node:26-bookworm-slim AS frontend
WORKDIR /app
COPY package.json package-lock.json ./
COPY src/yamm/shared/frontend/package.json src/yamm/shared/frontend/
COPY src/yamm/apps/thumbnail_viewer/frontend/package.json src/yamm/apps/thumbnail_viewer/frontend/
RUN npm ci --no-audit --no-fund
COPY src/yamm/shared/frontend src/yamm/shared/frontend
COPY src/yamm/apps/thumbnail_viewer/frontend src/yamm/apps/thumbnail_viewer/frontend
RUN npm run build

# --- 2. Python environment (imagededup builds a C++ extension) -----------------------------
# both Python stages use the same base image (the venv links to its /usr/local/bin/python3);
# uv is only needed for the build, the runtime image stays without it
FROM python:3.15-slim-bookworm AS python
COPY --from=ghcr.io/astral-sh/uv:0.9.30 /uv /usr/local/bin/uv
RUN apt-get update \
    && apt-get install -y --no-install-recommends g++ \
    && rm -rf /var/lib/apt/lists/*
# imagededup builds with -march=native; the wrapper makes the extension run on any x86-64
# CPU, not only on the build machine's (see docker/yamm/portable-cc)
COPY docker/yamm/portable-cc /usr/local/bin/portable-gcc
RUN ln -s portable-gcc /usr/local/bin/portable-g++
WORKDIR /app
# no bytecode in the image (~300 MB): Python writes it to PYTHONPYCACHEPREFIX at the first
# start, the venv itself is read-only for the container's user
ENV UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    CC=/usr/local/bin/portable-gcc \
    CXX=/usr/local/bin/portable-g++
# dependencies first (cached while only the code changes); ml: CPU torch for duplicate scans,
# clip: transformers for the semantic search (SigLIP 2);
# imagededup is always built anew: a cached wheel may come from a build with other flags
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv cache clean imagededup \
    && uv sync --frozen --no-default-groups --extra ml --extra clip --extra video --extra raw --no-install-project \
        --reinstall-package imagededup
COPY src ./src
# the build context has no .git, so hatch-vcs gets the version from the build argument;
# --reinstall-package: the uv cache would otherwise keep the version of an earlier build
# (docker compose passes YAMM_VERSION; see README "YAMM in a container")
ARG YAMM_VERSION=""
RUN --mount=type=cache,target=/root/.cache/uv \
    SETUPTOOLS_SCM_PRETEND_VERSION="${YAMM_VERSION:-0+unknown}" \
    uv sync --frozen --no-default-groups --extra ml --extra clip --extra video --extra raw --reinstall-package yamm
# what a CPU server never runs (~340 MB): torch's C++ test programs and test data, its
# headers (only for compiling extensions; YAMM uses no torch.compile), protoc, the test
# suites of the scientific packages, and the symbol tables of torch's libraries (the
# dynamic symbols stay; only C++ backtraces lose function names);
# torch_shm_manager stays (shared memory between processes)
RUN cd /opt/venv/lib/python3.15/site-packages \
    && rm -rf torch/test torch/include torch/lib/libtorchbind_test.so \
    && find torch/bin -mindepth 1 -maxdepth 1 ! -name torch_shm_manager -exec rm -rf {} + \
    && for pkg in numpy scipy sklearn pywt matplotlib networkx sympy pandas; do \
        [ -d "$pkg" ] && find "$pkg" -type d -name tests -prune -exec rm -rf {} +; \
    done; \
    strip --strip-unneeded torch/lib/libtorch_cpu.so torch/lib/libtorch_python.so

# --- 3. runtime ------------------------------------------------------------------------------
FROM python:3.15-slim-bookworm

# pg_dump/pg_restore 18 for backups (the server is PostgreSQL 18)
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-common ca-certificates \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install -y --no-install-recommends postgresql-client-18 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# docker-compose.yml points YAMM_CONFIG/TORCH_HOME/HF_HOME/PYTHONPYCACHEPREFIX at the project
# mounted at its host path
ENV PATH=/opt/venv/bin:$PATH \
    YAMM_CONFIG=/app/config \
    TORCH_HOME=/app/var/cache/torch \
    HF_HOME=/app/var/cache/huggingface \
    PYTHONPYCACHEPREFIX=/app/var/cache/pycache
COPY --from=python /opt/venv /opt/venv
COPY --from=python /app /app
COPY --from=frontend /app/src/yamm/apps/thumbnail_viewer/frontend/dist \
    ./src/yamm/apps/thumbnail_viewer/frontend/dist
RUN chmod -R a+rX /opt/venv /app

EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/api/health', timeout=4)"
# migrations first, then the server (config: /app/config/yamm.json or yamm.conf, overridable by YAMM__*)
CMD ["sh", "-c", "yamm-initdb && exec yamm-thumbnails"]
