"""Check image files before (or after) a folder import (``yamm-image-check``).

Every file is read the way the import and the thumbnails read it: the header (size,
format, frames), the EXIF data (camera, date) and the full picture. Each file is decoded
in a worker process, so a file that crashes the decoder or exhausts the memory only ends
that process: the files that were in work are then checked again one at a time, and the
one that ends its process is reported as a crash. Files are only read.
"""

import argparse
import sys
import time
import warnings
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import Future, ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from yamm.shared.cli import friendly_errors
from yamm.shared.exif import exif_camera
from yamm.shared.files import is_image, is_raw, iter_media
from yamm.shared.raw import raw_installed, raw_picture, read_raw
from yamm.shared.thumbnails import is_truncated_error

#: pictures above this many megapixels are reported (decoding them needs much memory)
DEFAULT_MAX_MEGAPIXELS = 100.0
CRASH = "Absturz: der Prozess wurde beim Lesen beendet (Decoder oder Speicher)"


@dataclass(frozen=True, slots=True)
class ImageReport:
    """What reading one file found; ``problem`` makes it unusable for the catalog."""

    path: Path
    problem: str | None = None
    warnings: tuple[str, ...] = ()
    format: str | None = None
    width: int | None = None
    height: int | None = None
    frames: int = 1

    @property
    def ok(self) -> bool:
        """Whether the file was read without problem and warning."""
        return self.problem is None and not self.warnings


def _check_raw(path: Path) -> ImageReport:
    """Read a RAW file as the import and the thumbnails do: data, then the preview."""
    try:
        info = read_raw(path)
        with raw_picture(path) as picture:
            picture.load()
    except Exception as exc:  # noqa: BLE001 - every decoder error is a finding
        return ImageReport(path, f"nicht lesbar: {type(exc).__name__}: {exc}", format="RAW")
    return ImageReport(path, None, (), "RAW", info.width, info.height)


def check_image(path: Path, max_megapixels: float = DEFAULT_MAX_MEGAPIXELS) -> ImageReport:
    """Read ``path`` completely and report what is wrong with it (blocking)."""
    try:
        if path.stat().st_size == 0:
            return ImageReport(path, "leere Datei (0 Byte)")
    except OSError as exc:
        return ImageReport(path, f"nicht lesbar: {exc}")
    if is_raw(path):
        return _check_raw(path)
    notes: list[str] = []
    fmt: str | None = None
    width = height = 0
    frames = 1
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            with Image.open(path) as img:
                fmt, (width, height) = img.format, img.size
                frames = getattr(img, "n_frames", 1)
                try:
                    exif_camera(img)
                except Exception as exc:  # noqa: BLE001 - any EXIF error is worth a note
                    notes.append(f"EXIF fehlerhaft: {type(exc).__name__}: {exc}")
                img.load()
        notes += [str(w.message) for w in caught]
    except Image.DecompressionBombError as exc:
        return ImageReport(path, f"zu groß für Pillow: {exc}")
    except Exception as exc:  # noqa: BLE001 - every decoder error is a finding
        if is_truncated_error(exc):
            problem = "abgeschnitten (Datei endet zu früh)"
        else:
            problem = f"nicht lesbar: {type(exc).__name__}: {exc}"
        return ImageReport(path, problem, tuple(notes), fmt, width or None, height or None)
    if width * height > max_megapixels * 1_000_000:
        notes.append(f"sehr groß: {width}×{height} = {width * height / 1e6:.0f} MP")
    if suffix_format(path) not in (None, fmt):
        notes.append(f"Endung {path.suffix} passt nicht zum Format {fmt}")
    return ImageReport(path, None, tuple(notes), fmt, width, height, frames)


_FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP", ".gif": "GIF"}


def suffix_format(path: Path) -> str | None:
    """Return the Pillow format a file's extension promises, if known."""
    return _FORMATS.get(path.suffix.lower())


@dataclass(slots=True)
class CheckSummary:
    """Counters of a check run."""

    checked: int = 0
    problems: list[ImageReport] = field(default_factory=list)
    warned: list[ImageReport] = field(default_factory=list)


def check_images(
    files: Sequence[Path],
    *,
    workers: int,
    max_megapixels: float = DEFAULT_MAX_MEGAPIXELS,
    on_report: Callable[[ImageReport], None] = lambda _: None,
    check: Callable[[Path, float], ImageReport] = check_image,
) -> CheckSummary:
    """Check ``files`` in ``workers`` processes; a crashing file is found one at a time.

    ``check`` must be a module-level function (it is sent to the worker processes).
    """
    summary = CheckSummary()

    def take(report: ImageReport) -> None:
        summary.checked += 1
        if report.problem:
            summary.problems.append(report)
        elif report.warnings:
            summary.warned.append(report)
        on_report(report)

    done: set[Path] = set()
    with ProcessPoolExecutor(workers) as pool:
        futures: dict[Future[ImageReport], Path] = {
            pool.submit(check, path, max_megapixels): path for path in files
        }
        try:
            for future in as_completed(futures):
                take(future.result())
                done.add(futures[future])
        except BrokenProcessPool:
            pass
    rest = [path for path in files if path not in done]
    pool = ProcessPoolExecutor(1)
    try:
        for path in rest:
            try:
                take(pool.submit(check, path, max_megapixels).result())
            except BrokenProcessPool:
                take(ImageReport(path, CRASH))
                pool.shutdown(cancel_futures=True)
                pool = ProcessPoolExecutor(1)
    finally:
        pool.shutdown()
    return summary


def collect(paths: Iterable[Path], *, recursive: bool) -> list[Path]:
    """Return the image files named or found below ``paths`` (sorted, no duplicates).

    Camera RAW files count with the ``raw`` extra.
    """
    raw = raw_installed()

    def wanted(path: Path) -> bool:
        return is_image(path) or (raw and is_raw(path))

    found: dict[Path, None] = {}
    for path in paths:
        if path.is_dir():
            files = iter_media(path, recursive=recursive, raw=raw)
            found |= dict.fromkeys(p for p in files if wanted(p))
        elif wanted(path):
            found[path] = None
    return list(found)


def _line(report: ImageReport) -> str:
    kind = "FEHLER " if report.problem else "WARNUNG"
    text = "; ".join(filter(None, (report.problem, *report.warnings)))
    return f"{kind} {report.path}: {text}"


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-image-check``: read image files completely and report broken ones."""
    parser = argparse.ArgumentParser(
        description="Read image files completely (header, EXIF, picture) and report broken "
        "ones; a file that crashes the decoder is found too. Files are only read."
    )
    parser.add_argument("paths", nargs="+", type=Path, help="folders or image files")
    parser.add_argument(
        "-n", "--no-recursive", action="store_true", help="do not look into sub-folders"
    )
    parser.add_argument(
        "-w", "--workers", type=int, default=2, help="worker processes (default: 2)"
    )
    parser.add_argument(
        "--max-megapixels",
        type=float,
        default=DEFAULT_MAX_MEGAPIXELS,
        help=f"warn above this size (default: {DEFAULT_MAX_MEGAPIXELS:g} MP)",
    )
    parser.add_argument(
        "-l", "--list", action="store_true", help="print only the paths of broken files"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="also list good files")
    args = parser.parse_args(argv)

    files = collect(args.paths, recursive=not args.no_recursive)
    if not files:
        sys.exit("keine Bilddateien gefunden")
    print(f"prüfe {len(files)} Dateien …", file=sys.stderr)
    start = time.perf_counter()

    def report(r: ImageReport) -> None:
        if args.list:
            if r.problem:
                print(r.path, flush=True)
        elif not r.ok:
            print(_line(r), flush=True)
        elif args.verbose:
            frames = f", {r.frames} Bilder" if r.frames > 1 else ""
            print(f"OK      {r.path} ({r.format} {r.width}×{r.height}{frames})", flush=True)

    summary = check_images(
        files,
        workers=max(1, args.workers),
        max_megapixels=args.max_megapixels,
        on_report=report,
    )
    print(
        f"{summary.checked} Dateien in {time.perf_counter() - start:.1f} s geprüft: "
        f"{len(summary.problems)} fehlerhaft, {len(summary.warned)} mit Warnung",
        file=sys.stderr,
    )
    sys.exit(1 if summary.problems else 0)
