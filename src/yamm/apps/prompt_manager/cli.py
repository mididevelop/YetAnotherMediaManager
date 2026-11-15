"""``yamm-prompts-import``: read prompt sidecars next to the images into the catalog."""

import argparse
import asyncio
import sys
from pathlib import Path

from yamm.apps.prompt_manager.importer import PromptImportProgress, import_prompts
from yamm.shared.catalogs import add_catalog_argument, cli_database
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.db_maintenance import analyze_changed
from yamm.shared.logging import configure_logging


async def _run(folders: list[Path] | None, recursive: bool, database: DatabaseSettings) -> None:
    engine = create_engine(database)
    try:
        p = await import_prompts(create_session_factory(engine), folders, recursive=recursive)
        await analyze_changed(engine)
    finally:
        await engine.dispose()
    _report(p)


def _report(p: PromptImportProgress) -> None:
    print(
        f"{p.folders} Ordner, {p.files} JSON-Dateien: {p.new} neu, {p.updated} geändert, "
        f"{p.unchanged} unverändert, {p.ignored} keine Prompts, {p.failed} Fehler\n"
        f"{p.linked} Bilder mit Prompt, {p.unmatched} Prompts ohne Bild im Katalog, "
        f"{p.dated} Bilder mit dem Prompt-Datum datiert",
        file=sys.stderr,
    )
    for error in p.errors:
        print(f"  {error}", file=sys.stderr)


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """Read ``*.json`` prompt sidecars and link them to the catalog images next to them."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument(
        "folders", nargs="*", type=Path, help="folders to read (default: every catalog folder)"
    )
    parser.add_argument("-r", "--recursive", action="store_true", help="include sub-folders")
    add_catalog_argument(parser)
    args = parser.parse_args(argv)
    config = load_default_config()
    configure_logging(config.get("LogLevel", "WARNING"))
    folders = [f.expanduser().resolve() for f in args.folders] or None
    if folders and (bad := [f for f in folders if not f.is_dir()]):
        parser.error(f"no directory: {', '.join(map(str, bad))}")
    database = cli_database(config, args.catalog)
    asyncio.run(_run(folders, args.recursive, database))
