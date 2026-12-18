"""``yamm-analyse``: compute the embeddings of catalog images that have none yet.

The same work as the server's analysis jobs, for a first run over a large catalog in a
terminal: the CNN embeddings (similar-image search, duplicate scans) and, with
``--clip``, the SigLIP embeddings of the semantic search. Embeddings are stored every
100 images, so stopping with Ctrl+C keeps what was done.
"""

import argparse
import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Any

from yamm.apps.duplicate_finder.api import (
    ThumbnailInput,
    catalog_files,
    default_cnn_factory,
    ml_installed,
)
from yamm.apps.duplicate_finder.service import ScanProgress, encode_outdated
from yamm.apps.semantic_search import service as clip_service
from yamm.apps.semantic_search.analysis import (
    CLIP_MISSING,
    default_encoder_factory,
    thumbnail_source,
)
from yamm.apps.semantic_search.coverage import encode_phrases
from yamm.apps.semantic_search.encoder import ImageTextEncoder, clip_installed
from yamm.apps.semantic_search.prompt_fit import encode_prompts
from yamm.apps.semantic_search.settings import SearchSettings
from yamm.apps.semantic_search.variant_fit import encode_variant_texts
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.backup import database_of
from yamm.shared.catalogs import add_catalog_argument, cli_database
from yamm.shared.cli import friendly_errors
from yamm.shared.config import config_path, load_config
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.db_maintenance import analyze_changed
from yamm.shared.logging import configure_logging

if TYPE_CHECKING:
    from imagededup.methods import CNN


async def _report_until_done(progress: ScanProgress, task: asyncio.Task[Any]) -> None:
    while not task.done():
        await asyncio.wait({task}, timeout=10)
        if progress.phase == "encoding":
            eta = f" · noch ca. {progress.eta_seconds / 60:.0f} min" if progress.eta_seconds else ""
            print(f"{progress.processed}/{progress.to_encode} analysiert{eta}", flush=True)


async def _analyse(database: DatabaseSettings, thumbnails: ThumbnailInput | None) -> ScanProgress:
    engine = create_engine(database)
    progress = ScanProgress()

    async def load_cnn() -> CNN:
        print("Lädt das ResNet-50-Modell …", flush=True)
        return await asyncio.to_thread(default_cnn_factory)

    try:
        async with create_session_factory(engine)() as session:
            files = await catalog_files(session)
            print(f"{len(files)} Katalogbilder, prüfe gespeicherte Analysen …", flush=True)
            source = await thumbnails.source(session, files) if thumbnails else None
            task = asyncio.create_task(
                encode_outdated(
                    session,
                    load_cnn,
                    files,
                    progress=progress,
                    checkpoint=session.commit,
                    source=source,
                    model_suffix=thumbnails.model_suffix if thumbnails else "",
                )
            )
            await _report_until_done(progress, task)
            await task
            await session.commit()
        await analyze_changed(engine)
        return progress
    finally:
        await engine.dispose()


async def _analyse_clip(
    database: DatabaseSettings, search: SearchSettings, thumbnails: ThumbnailInput
) -> ScanProgress:
    engine = create_engine(database)
    progress = ScanProgress()

    async def load_encoder() -> ImageTextEncoder:
        print(f"Lädt das Modell {search.model} …", flush=True)
        return await asyncio.to_thread(default_encoder_factory, search)

    try:
        async with create_session_factory(engine)() as session:
            files = await clip_service.catalog_files(session)
            print(f"{len(files)} Bilddateien, prüfe gespeicherte Inhaltsanalysen …", flush=True)
            task = asyncio.create_task(
                clip_service.encode_outdated(
                    session,
                    load_encoder,
                    files,
                    search.model,
                    progress=progress,
                    checkpoint=session.commit,
                    source=thumbnail_source(thumbnails),
                    batch_size=search.batch_size,
                )
            )
            await _report_until_done(progress, task)
            await task
            await session.commit()
            prompts = await encode_prompts(
                session, load_encoder, search.model, checkpoint=session.commit
            )
            if prompts:
                print(f"{prompts} Prompt-Texte für die Prompt-Passung kodiert", flush=True)
            phrases = await encode_phrases(
                session, load_encoder, search.model, checkpoint=session.commit
            )
            if phrases:
                print(f"{phrases} Prompt-Phrasen für die Prompt-Abdeckung kodiert", flush=True)
            realised = await encode_variant_texts(
                session, load_encoder, search.model, checkpoint=session.commit
            )
            if realised:
                print(f"{realised} Prompts mit gezogenen Varianten kodiert", flush=True)
            await session.commit()
        await analyze_changed(engine)
        return progress
    finally:
        await engine.dispose()


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-analyse``: analyse catalog images for the similar-image and semantic search."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    add_catalog_argument(parser)
    parser.add_argument(
        "--originals",
        action="store_true",
        help="read the image files instead of their thumbnails (<Duplicates> FromThumbnails)",
    )
    clip = parser.add_mutually_exclusive_group()
    clip.add_argument(
        "--clip", action="store_true", help="afterwards analyse for the semantic search too"
    )
    clip.add_argument(
        "--clip-only", action="store_true", help="only analyse for the semantic search"
    )
    args = parser.parse_args(argv)
    config = load_config(args.config)
    configure_logging(config.get("LogLevel", "WARNING"))
    if not args.clip_only and not ml_installed():
        raise SystemExit("ML dependencies missing, run: uv sync --extra ml")
    if (args.clip or args.clip_only) and not clip_installed():
        raise SystemExit(CLIP_MISSING)
    database = cli_database(config, args.catalog)
    settings = ThumbnailViewerSettings.from_config(config)
    cached = ThumbnailInput(settings.cache_dir, database_of(database), settings.pregen_sizes[0])
    if not args.clip_only:
        thumbnails = cached if settings.analyse_thumbnails and not args.originals else None
        p = asyncio.run(_analyse(database, thumbnails))
        print(
            f"{p.total} Katalogbilder: {p.encoded} neu analysiert, {p.reused} waren schon "
            f"analysiert, {p.unreadable} nicht lesbar"
        )
    if args.clip or args.clip_only:
        # the semantic search always reads the thumbnails (its model works on 224 px)
        p = asyncio.run(_analyse_clip(database, settings.search, cached))
        print(
            f"Inhaltssuche, {p.total} Bilddateien: {p.encoded} neu analysiert, {p.reused} "
            f"waren schon analysiert, {p.unreadable} nicht lesbar"
        )
