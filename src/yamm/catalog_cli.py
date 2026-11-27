"""``yamm-catalog``: list, create, change, choose and delete catalogs; copy tag trees.

Each catalog is a database of its own (see :mod:`yamm.shared.catalogs`). ``use`` sets the
catalog the command line tools and the next server start work on; a running server
switches in its UI. ``delete`` writes a safety backup first and is refused while a
server uses the catalog.
"""

import argparse
import asyncio
import sys
from pathlib import Path

from yamm.backup import BackupError, BackupSettings, create_backup, find_tools
from yamm.shared.catalog_profile import DEFAULT_KIND, CatalogKind
from yamm.shared.catalogs import Catalog, CatalogError, CatalogManager, CatalogSettings
from yamm.shared.cli import friendly_errors
from yamm.shared.config import config_path, load_config
from yamm.shared.logging import configure_logging

SKIP_HELP = "leave out this tag with its sub-tags (repeat)"
KIND_HELP = "catalog type: generative (AI images), photo (photography) or mixed (everything)"
#: how ``list`` shows the catalog types
KIND_LABELS = {
    CatalogKind.GENERATIVE: "KI-Bilder",
    CatalogKind.PHOTO: "Fotografie",
    CatalogKind.MIXED: "Gemischt",
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage YAMM catalogs (one database each).")
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show all catalogs (* = in use)")

    create = sub.add_parser("create", help="create a new, empty catalog")
    create.add_argument("name", help="display name, e.g. Privat")
    create.add_argument("--color", help="colour like #0ea5e9 (default: the next free one)")
    create.add_argument(
        "--kind", choices=list(CatalogKind), default=DEFAULT_KIND.value, help=KIND_HELP
    )
    create.add_argument(
        "--protect-files", action="store_true", help="no XMP export, no deleting files"
    )
    create.add_argument(
        "--folder-split", action="store_true", help="allow splitting numbered folders"
    )
    create.add_argument(
        "--hotfolder", action="store_true", help="unpack archives of a watched 'hotfolder'"
    )
    create.add_argument(
        "--folder-limit", type=int, default=2500, metavar="N", help="images per numbered folder"
    )
    create.add_argument(
        "--embeddings-from", metavar="NAME", help="copy the CNN embeddings of this catalog"
    )
    create.add_argument("--tags-from", metavar="NAME", help="copy the tag tree of this catalog")
    create.add_argument("--skip-tag", action="append", default=[], metavar="PATH", help=SKIP_HELP)
    create.add_argument("--use", action="store_true", help="make it the catalog in use")

    tags = sub.add_parser("tags", help="copy missing tags from one catalog into another")
    tags.add_argument("source")
    tags.add_argument("target")
    tags.add_argument("--skip-tag", action="append", default=[], metavar="PATH", help=SKIP_HELP)
    tags.add_argument("--dry-run", action="store_true", help="only list what would be created")

    change = sub.add_parser("set", help="change name, colour, type, file protection, folders")
    change.add_argument("catalog")
    change.add_argument("--name")
    change.add_argument("--color")
    change.add_argument("--kind", choices=list(CatalogKind), help=KIND_HELP)
    change.add_argument(
        "--protect-files", action=argparse.BooleanOptionalAction, help="protect the files"
    )
    change.add_argument(
        "--folder-split",
        action=argparse.BooleanOptionalAction,
        help="allow splitting numbered folders in the folder view",
    )
    change.add_argument(
        "--hotfolder",
        action=argparse.BooleanOptionalAction,
        help="unpack the archives of a watched folder named 'hotfolder'",
    )
    change.add_argument("--folder-limit", type=int, metavar="N", help="images per numbered folder")

    use = sub.add_parser("use", help="choose the catalog in use")
    use.add_argument("catalog")

    delete = sub.add_parser("delete", help="delete a catalog (its database)")
    delete.add_argument("catalog")
    delete.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    delete.add_argument("--no-backup", action="store_true", help="skip the safety backup")
    return parser


def _line(catalog: Catalog, active: str) -> str:
    marker = "*" if catalog.database == active else " "
    options = (
        ("Standard", catalog.default),
        ("Dateischutz", catalog.protect_files),
        ("Ordner aufteilen", catalog.folder_split),
        (f"Hotfolder, {catalog.folder_limit} je Ordner", catalog.hotfolder),
    )
    flags = [f for f, on in options if on]
    extra = f"  ({', '.join(flags)})" if flags else ""
    kind = KIND_LABELS[catalog.kind]
    return (
        f"{marker} {catalog.name:<24} {catalog.database:<32} {catalog.color or '-':<8} "
        f"{kind:<10}{extra}"
    )


async def _copy_tags(
    manager: CatalogManager, source: str, target: str, skip: list[str], dry_run: bool = False
) -> None:
    from yamm.apps.thumbnail_viewer.tag_transfer import (
        preview_between,
        transfer_between,
        with_subtrees,
    )

    previewed = await preview_between(manager, source, target)
    exclude = with_subtrees((p.tag for p in previewed), skip)
    if dry_run:
        for item in previewed:
            if item.tag.path in exclude:
                print(f"  skip  {item.tag.path}")
            elif not item.exists:
                print(f"  new   {item.tag.path}  ({item.tag.images} images in {source})")
        return
    result = await transfer_between(manager, source, target, exclude)
    print(
        f"{len(result.created)} tags created, {result.existing} existed already, "
        f"{result.excluded} left out"
    )


async def _run(
    args: argparse.Namespace, settings: CatalogSettings, backups: BackupSettings
) -> None:
    manager = CatalogManager(settings)
    match args.command:
        case "list":
            active = settings.active()
            for catalog in await manager.list_catalogs():
                print(_line(catalog, active))
        case "create":
            source = await manager.find(args.embeddings_from) if args.embeddings_from else None
            catalog = await manager.create(
                args.name,
                color=args.color,
                kind=args.kind,
                protect_files=args.protect_files,
                folder_split=args.folder_split,
                hotfolder=args.hotfolder,
                folder_limit=args.folder_limit,
            )
            print(f"catalog {catalog.name!r} created (database {catalog.database})")
            if source is not None:
                copied = await manager.copy_embeddings(source.database, catalog.database)
                print(f"{copied} embeddings copied from {source.name!r}")
            if args.tags_from:
                await _copy_tags(manager, args.tags_from, catalog.database, args.skip_tag)
            if args.use:
                settings.set_active(catalog.database)
                print(f"now using {catalog.name!r}")
        case "tags":
            await _copy_tags(manager, args.source, args.target, args.skip_tag, args.dry_run)
        case "set":
            catalog = await manager.find(args.catalog)
            catalog = await manager.update(
                catalog.database,
                name=args.name,
                color=args.color,
                kind=args.kind,
                protect_files=args.protect_files,
                folder_split=args.folder_split,
                hotfolder=args.hotfolder,
                folder_limit=args.folder_limit,
            )
            print(_line(catalog, settings.active()))
        case "use":
            catalog = await manager.find(args.catalog)
            settings.set_active(catalog.database)
            print(
                f"now using {catalog.name!r} ({catalog.database}); a running server keeps its "
                "catalog until it is switched in the UI or restarted"
            )
        case "delete":
            catalog = await manager.find(args.catalog)
            if catalog.default:
                raise CatalogError("the default catalog cannot be deleted (use yamm-reset)")
            if not args.yes:
                answer = await asyncio.to_thread(
                    input,
                    f"Delete catalog {catalog.name!r} (database {catalog.database}) with all its "
                    "tags and metadata? Type its name to confirm: ",
                )
                if answer.strip() != catalog.name:
                    sys.exit("aborted")
            if not args.no_backup:
                tools = find_tools(backups)
                db = settings.settings_for(catalog.database)
                safety = await asyncio.to_thread(
                    create_backup, tools, db, backups.options().directory
                )
                print(f"safety backup: {safety.path} (yamm-restore brings the catalog back)")
            await manager.delete(catalog.database)
            print(f"catalog {catalog.name!r} deleted")


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-catalog`` entry point."""
    args = _parser().parse_args(argv)
    configure_logging("WARNING")
    config = load_config(args.config)
    try:
        asyncio.run(
            _run(args, CatalogSettings.from_config(config), BackupSettings.from_config(config))
        )
    except CatalogError as exc:
        sys.exit(str(exc))
    except BackupError as exc:
        sys.exit(f"safety backup failed, nothing was deleted: {exc} (or use --no-backup)")
