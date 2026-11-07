"""``yamm-darktable-info``: analyse a Darktable library without modifying it."""

import argparse
from collections import Counter
from pathlib import Path

from yamm.apps.darktable_manager.library import DarktableLibrary, snapshot
from yamm.apps.darktable_manager.models import DtImage
from yamm.apps.darktable_manager.settings import DarktableSettings
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config
from yamm.shared.logging import configure_logging


def _print_images(images: list[DtImage], *, check_files: bool) -> None:
    ratings = Counter(img.rating for img in images)
    rejected = sum(img.rejected for img in images)
    dates = sorted(img.taken_at for img in images if img.taken_at)
    print(f"Bilder:          {len(images)}  (Versionen > 0: {sum(i.version > 0 for i in images)})")
    print("Bewertung:       " + "  ".join(f"{s}★ {ratings.get(s, 0)}" for s in range(6)))
    print(f"Abgelehnt:       {rejected}")
    print(f"Farblabels:      {sum(bool(i.color_labels) for i in images)} Bilder")
    if dates:
        print(f"Aufnahmedatum:   {dates[0]:%Y-%m-%d} … {dates[-1]:%Y-%m-%d}")
    if check_files:
        missing = [i for i in images if not i.local_path.is_file()]
        print(f"Fehlende Dateien: {len(missing)}")
        for img in missing[:5]:
            print(f"  {img.local_path}")


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """Print a summary of film rolls, images, ratings and the tag hierarchy."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, help="override <Darktable> Library")
    parser.add_argument("--data", type=Path, help="override <Darktable> Data")
    parser.add_argument(
        "--check-files", action="store_true", help="check that every image file exists"
    )
    args = parser.parse_args(argv)

    configure_logging("WARNING")
    settings = DarktableSettings.from_config(load_default_config())
    if args.library or args.data:
        library = args.library or settings.library
        settings = DarktableSettings(
            library=library,
            data=args.data or library.with_name("data.db"),
            snapshot_dir=settings.snapshot_dir,
            path_map=settings.path_map,
        )

    copies = snapshot(settings.files, settings.snapshot_dir)
    with DarktableLibrary(copies, path_map=settings.path_map) as lib:
        print(f"Quelle:          {settings.library}  (Schema {lib.schema_version()})")
        rolls = lib.film_rolls()
        images = list(lib.iter_images())
        per_roll = Counter(img.film_id for img in images)
        print(f"Filmrollen:      {len(rolls)}")
        for roll in rolls:
            state = "ok" if roll.local_folder.is_dir() else "FEHLT"
            print(f"  {per_roll.get(roll.id, 0):>6}  {state:5}  {roll.local_folder}")
        _print_images(images, check_files=args.check_files)

        total, unknown = lib.tag_link_pairing()
        if unknown:
            print(
                f"WARNUNG: {unknown} von {total} Tag-Zuordnungen verweisen auf Tags, die in "
                f"{settings.data} fehlen – passen Library und Data zusammen?"
            )
        usage = lib.tag_usage()
        tags = complete_hierarchy(lib.tags())
        print(f"Tags:            {sum(t.id is not None for t in tags)} (+ fehlende Elternebenen)")
        for tag in tags:
            count = usage.get(tag.id, 0) if tag.id is not None else "-"
            print(f"  {'  ' * tag.depth}{tag.name}  [{count}]")
