"""``yamm-exchange``: pack catalog images into an exchange zip or import one.

See ``specs/austausch.md``.

``export`` packs the images given by ids, a folder or tags with their sidecars and
catalog data; ``import`` unpacks an archive below a folder and takes it into the catalog
(nothing is overwritten). Both work next to a running server; after an import the server
analyses the new images with its next analysis (or run ``yamm-analyse``).
"""

import argparse
import asyncio
import sys
from pathlib import Path

from yamm.apps.thumbnail_viewer.catalog import ImageFilter, MissingMode
from yamm.apps.thumbnail_viewer.exchange import (
    ExchangeError,
    ImportProgress,
    import_archive,
    plan_export,
    write_archive,
)
from yamm.backup import database_of
from yamm.shared.catalog_profile import Feature, has_feature
from yamm.shared.catalogs import add_catalog_argument, cli_database, read_catalog
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.logging import configure_logging


def _ids(raw: str) -> list[int]:
    try:
        return [int(part) for part in raw.split(",") if part.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"no list of image ids: {raw!r}") from exc


async def _export(args: argparse.Namespace, database: DatabaseSettings) -> None:
    engine = create_engine(database)
    try:
        catalog = await read_catalog(engine, database_of(database), default=True)
        f = None
        if not args.ids:
            f = ImageFilter(
                tags=tuple(args.tag),
                match_all=not args.any,
                folder=args.folder,
                recursive=args.recursive,
                include_rejected=True,
                missing=MissingMode.SHOW,
            )
        async with create_session_factory(engine)() as session:
            items, missing = await plan_export(session, f, args.ids, originals=args.originals)
    finally:
        await engine.dispose()
    if not items:
        sys.exit("keine Dateien zum Packen")
    target = Path(args.archive)
    progress = await asyncio.to_thread(
        write_archive, items, target, catalog=catalog.name if catalog else None
    )
    print(
        f"{progress.images} Bilder, {progress.done} Dateien, "
        f"{progress.bytes / 2**20:.1f} MB → {target}"
        + (f" ({missing} fehlende Dateien übersprungen)" if missing else ""),
        file=sys.stderr,
    )


async def _import(args: argparse.Namespace, database: DatabaseSettings) -> ImportProgress:
    engine = create_engine(database)
    try:
        catalog = await read_catalog(engine, database_of(database), default=True)
        return await import_archive(
            create_session_factory(engine),
            Path(args.archive),
            args.target,
            prompts=catalog is None or has_feature(catalog, Feature.PROMPTS),
            raw=catalog is not None and has_feature(catalog, Feature.RAW),
        )
    finally:
        await engine.dispose()


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-exchange``: exchange catalog images with another YAMM as a zip."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="pack images with sidecars and catalog data")
    export.add_argument("archive", help="the zip to write")
    export.add_argument("--ids", type=_ids, default=[], help="image ids, comma separated")
    export.add_argument("--folder", help="only images in this folder")
    export.add_argument("-r", "--recursive", action="store_true", help="include sub-folders")
    export.add_argument("--tag", action="append", default=[], help="filter by tag (repeat)")
    export.add_argument("--any", action="store_true", help="any of the tags instead of all")
    export.add_argument(
        "--originals", action="store_true", help="add the originals of upscaled images"
    )
    add_catalog_argument(export)
    importing = commands.add_parser("import", help="unpack an archive and catalog it")
    importing.add_argument("archive", help="the exchange zip")
    importing.add_argument("target", help="folder to unpack into (created if needed)")
    add_catalog_argument(importing)
    args = parser.parse_args(argv)
    if args.command == "export" and not (args.ids or args.folder or args.tag):
        parser.error("choose --ids, --folder or --tag")
    config = load_default_config()
    configure_logging(config.get("LogLevel", "WARNING"))
    database = cli_database(config, args.catalog)
    if args.command == "import":
        args.target = Path(args.target).expanduser().resolve()
    try:
        if args.command == "export":
            asyncio.run(_export(args, database))
            return
        p = asyncio.run(_import(args, database))
    except ExchangeError as exc:
        sys.exit(str(exc))
    print(
        f"{p.imported} neue Bilder, {p.merged} ergänzt, {p.renamed} umbenannt, "
        f"{p.reused_files} Dateien schon vorhanden → {p.target}",
        file=sys.stderr,
    )
    for error in p.errors:
        print(f"  {error}", file=sys.stderr)
