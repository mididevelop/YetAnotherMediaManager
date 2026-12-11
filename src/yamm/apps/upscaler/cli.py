"""``yamm-upscale``: upscale single images or whole folders with Upscayl."""

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

from yamm.apps.upscaler.batch import (
    ItemStatus,
    UpscaleBatch,
    UpscaleItem,
    collect_inputs,
    plan_batch,
    run_batch,
)
from yamm.apps.upscaler.commands import OUTPUT_FORMATS, SCALES
from yamm.apps.upscaler.runner import path_formatter, resolve_binary
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.apps.upscaler.store import record_upscales
from yamm.shared.catalogs import add_catalog_argument, cli_database
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="yamm-upscale", description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="image files and/or folders")
    parser.add_argument("-r", "--recursive", action="store_true", help="include sub-folders")
    parser.add_argument("-o", "--output-dir", type=Path, help="default: <Upscaler> OutputDir")
    parser.add_argument("-n", "--model", help="default: <Upscaler> Model")
    parser.add_argument("-s", "--scale", type=int, choices=sorted(SCALES))
    parser.add_argument("-f", "--format", choices=sorted(OUTPUT_FORMATS))
    parser.add_argument("--overwrite", action="store_true", help="replace existing outputs")
    parser.add_argument("--dry-run", action="store_true", help="only print the commands")
    parser.add_argument(
        "--no-db", action="store_true", help="do not record results (viewer marks/links)"
    )
    add_catalog_argument(parser)
    return parser


def _overrides(args: argparse.Namespace) -> dict[str, Any]:
    pairs = (("model", args.model), ("scale", args.scale), ("output_format", args.format))
    return {name: value for name, value in pairs if value is not None}


async def _record(database: DatabaseSettings, batch: UpscaleBatch) -> int:
    engine = create_engine(database)
    try:
        async with create_session_factory(engine)() as session, session.begin():
            return await record_upscales(session, batch.items)
    finally:
        await engine.dispose()


def record(database: DatabaseSettings, batch: UpscaleBatch) -> None:
    """Store finished items so the viewer marks their sources; warn if the DB is down."""
    try:
        asyncio.run(_record(database, batch))
    except (OSError, ConnectionError) as exc:
        log.warning("results not recorded, database unreachable: %s", exc)
        print(f"Hinweis: Ergebnisse nicht in der Datenbank vermerkt ({exc})", file=sys.stderr)


@friendly_errors
def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the number of failed images (capped at 1 as exit code)."""
    args = _parser().parse_args(argv)
    config = load_default_config()
    configure_logging(config.get("LogLevel", "WARNING"))
    settings = UpscalerSettings.from_config(config)

    inputs = collect_inputs(args.inputs, recursive=args.recursive)
    if not inputs:
        print("Keine Bilder gefunden.", file=sys.stderr)
        return 1
    batch = plan_batch(
        inputs,
        settings,
        output_dir=args.output_dir,
        overwrite=args.overwrite,
        **_overrides(args),
    )
    total = len(batch.items)

    if args.dry_run:
        binary = resolve_binary(settings.defaults.binary)
        for item in batch.items:
            marker = "skip " if item.status is ItemStatus.SKIPPED else ""
            print(marker + " ".join(item.command.to_args(path_formatter(binary))))
        return 0

    def report(item: UpscaleItem) -> None:
        done = batch.finished
        detail = f"{item.seconds} s" if item.status is ItemStatus.DONE else item.error
        print(f"[{done}/{total}] {item.status.value:7} {item.input_path} -> {item.output_path} "
              f"({detail})", flush=True)  # fmt: skip

    for item in batch.items:
        if item.status is ItemStatus.SKIPPED:
            print(f"[-/{total}] skipped {item.input_path} ({item.output_path} exists)")
    run_batch(batch, settings.timeout, on_item=report)
    if not args.no_db and batch.count(ItemStatus.DONE):
        record(cli_database(config, args.catalog), batch)

    failed = batch.count(ItemStatus.FAILED)
    print(
        f"{batch.count(ItemStatus.DONE)} hochskaliert, {batch.count(ItemStatus.SKIPPED)} "
        f"übersprungen, {failed} fehlgeschlagen → {args.output_dir or settings.output_dir}"
    )
    return min(failed, 1)


def run() -> None:
    """Console-script entry point."""
    sys.exit(main())
