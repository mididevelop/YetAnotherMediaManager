"""What the installation consists of (``/api/about``), for the "Über YAMM" dialog.

The YAMM, Python and database versions, the AI models in use (with the revision found
in the Hugging Face cache, i.e. the version actually downloaded) and the versions of the
main libraries. Nothing is loaded or downloaded: an optional extra that is not installed
shows as such, a model not downloaded yet has no revision.
"""

import asyncio
import importlib.util
import os
import platform
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from yamm import __version__
from yamm.apps.thumbnail_viewer.deps import AppState, SessionDep, StateDep
from yamm.apps.thumbnail_viewer.schemas import (
    AboutOut,
    DatabaseInfoOut,
    LibraryOut,
    ModelInfoOut,
)
from yamm.apps.upscaler.commands import DEFAULT_MODEL as DEFAULT_UPSCALE_MODEL

router = APIRouter(prefix="/api/about", tags=["about"])

#: the libraries listed, in this order (distribution names)
LIBRARIES = (
    "fastapi",
    "uvicorn",
    "pydantic",
    "sqlalchemy",
    "asyncpg",
    "psycopg",
    "pgvector",
    "alembic",
    "pillow",
    "numpy",
    "torch",
    "torchvision",
    "transformers",
    "imagededup",
    "scikit-learn",
    "av",
    "pypdfium2",
)
#: the CNN of the duplicate finder (see ``duplicate_finder/features.py``; not imported
#: here, that would load torch)
CNN_MODEL = "ResNet-50 (torchvision, IMAGENET1K_V2), bis layer3 + GeM"
CNN_WEIGHTS = "resnet50-*.pth"


def package_version(name: str) -> str | None:
    """Return the installed version of the distribution ``name`` (``None``: missing)."""
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def installed(*modules: str) -> bool:
    """Whether all ``modules`` can be imported (without importing them)."""
    return all(importlib.util.find_spec(m) is not None for m in modules)


def hf_revision(model_dir: Path, model: str) -> str | None:
    """Return the commit of ``model`` downloaded into the Hugging Face cache ``model_dir``.

    ``None`` if it was not downloaded yet; a local folder as ``model`` has none either.
    """
    ref = model_dir / f"models--{model.replace('/', '--')}" / "refs" / "main"
    try:
        return ref.read_text().strip() or None
    except OSError:
        return None


def cnn_weights() -> str | None:
    """Return the file name of the downloaded ResNet-50 weights (``None``: not yet)."""
    home = os.environ.get("TORCH_HOME")
    base = Path(home) if home else Path.home() / ".cache" / "torch"
    found = sorted((base / "hub" / "checkpoints").glob(CNN_WEIGHTS))
    return found[-1].name if found else None


def models(state: AppState) -> list[ModelInfoOut]:
    """Describe the AI models of this installation (blocking: reads the caches)."""
    settings = state.settings
    search, captions = settings.search, settings.captions
    clip = installed("torch", "transformers")
    where = f"{captions.dtype}, CPU"
    if captions.agent is not None:
        where = f"GPU des Upscale-Agenten, wenn er das Modell hat, sonst {where}"
    upscaler = settings.upscaler
    upscale_model = str(upscaler.section.get("Model", DEFAULT_UPSCALE_MODEL))
    return [
        ModelInfoOut(
            key="captions",
            purpose="Titel, Beschreibungen, Tag-Vorschläge und Prompt-Umwandlung (KI)",
            model=captions.model,
            revision=hf_revision(captions.model_dir, captions.model),
            details=f"Sprache {captions.language}, {where}",
            installed=clip,
            extra="clip",
        ),
        ModelInfoOut(
            key="search",
            purpose="Inhaltssuche, ähnlicher Inhalt, Tag-Vorschläge, Themen, Geschmack",
            model=search.model,
            revision=hf_revision(search.model_dir, search.model),
            details="768 Merkmale je Bild, CPU",
            installed=clip,
            extra="clip",
        ),
        ModelInfoOut(
            key="duplicates",
            purpose="Duplikate und ähnliche Bilder",
            model=CNN_MODEL,
            revision=cnn_weights(),
            details="1024 Merkmale je Bild (imagededup), CPU",
            installed=installed("torch", "imagededup"),
            extra="ml",
        ),
        ModelInfoOut(
            key="upscale",
            purpose="Hochskalieren (Upscayl, Vulkan)",
            model=upscale_model,
            revision=None,
            details=(
                f"über den Upscale-Agenten {upscaler.agent_url}"
                if upscaler.agent_url
                else f"Programm {upscaler.section.get('Binary', 'upscayl-bin')}"
            ),
            installed=True,
            extra=None,
        ),
    ]


async def database_info(state: AppState, session: SessionDep) -> DatabaseInfoOut:
    """Return the PostgreSQL and pgvector versions and this catalog's schema revision."""
    server = await session.scalar(text("SHOW server_version"))
    pgvector = await session.scalar(
        text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
    )
    try:
        schema = await session.scalar(text("SELECT version_num FROM alembic_version"))
    except DBAPIError:  # a catalog without the Alembic table just has none
        await session.rollback()
        schema = None
    catalog = state.catalog
    return DatabaseInfoOut(
        server=str(server).split(" ")[0] if server else None,
        pgvector=pgvector,
        catalog=catalog.name,
        database=catalog.database,
        schema_revision=schema,
    )


@router.get("")
async def about(state: StateDep, session: SessionDep) -> AboutOut:
    """Return the versions of YAMM, Python, the database, the AI models and libraries."""
    model_list = await asyncio.to_thread(models, state)
    return AboutOut(
        version=__version__,
        python=platform.python_version(),
        platform=f"{platform.system()} {platform.release()} ({platform.machine()})",
        executable=sys.executable,
        database=await database_info(state, session),
        models=model_list,
        libraries=[LibraryOut(name=n, version=package_version(n)) for n in LIBRARIES],
    )
