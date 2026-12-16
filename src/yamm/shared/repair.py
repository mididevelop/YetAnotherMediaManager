"""Repair truncated image files: decode tolerantly, write them anew (spec: reparieren).

A truncated file (its end is missing, e.g. after an aborted copy) is decoded in Pillow's
tolerant mode, which fills the missing part: grey (128) in a baseline JPEG, zeros (black
or transparent) in a PNG. A repaired file is complete again:

* ``crop``: the filled strip at the bottom is cut away, so the image is smaller but
  shows only what the file holds. The strip is the run of rows at the bottom that are
  all the fill colour; in a JPEG the band of blocks (MCU row) the file ended in goes
  too, its right part is filled. A progressive JPEG has no such strip (it shows the
  whole image blurred): it can only be rewritten.
* ``rewrite``: the decoded image is written as it is, the filled part stays.

Only JPEG and PNG files are repaired (Pillow cannot decode a truncated WebP at all).
EXIF, ICC profile, XMP, comments and PNG text chunks (e.g. a prompt) are carried over;
a rewritten JPEG keeps its quantisation tables, a cropped one is saved at quality 95 with
its chroma subsampling. Nothing here touches the original file: :func:`repair_image`
writes the result to a new file, which is checked by decoding it strictly.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from PIL import Image, JpegImagePlugin, PngImagePlugin

from yamm.shared.thumbnails import is_truncated_error, strict_decoding, tolerant_decoding

#: JPEG quality of a cropped JPEG (a rewritten one keeps its own tables)
CROP_QUALITY = 95
#: a JPEG block is 8 pixels wide: a filled run this long at a row's end is no coincidence
_JPEG_BLOCK = 8


class RepairMode(StrEnum):
    """How a truncated file is repaired."""

    CROP = "crop"
    REWRITE = "rewrite"


class RepairError(OSError):
    """A file that cannot be repaired (the reason is the message)."""


class NotTruncatedError(RepairError):
    """The file decodes strictly: nothing to repair."""


@dataclass(frozen=True, slots=True)
class Repaired:
    """The result of a repair: size of the new file and the rows cut away (``crop``)."""

    width: int
    height: int
    cropped: int = 0


def _uniform(img: Image.Image, top: int, fill: Any) -> bool:
    """Whether all rows from ``top`` to the bottom have the colour ``fill``."""
    band = img.crop((0, top, img.width, img.height))
    extrema: Any = band.getextrema()
    if len(band.getbands()) == 1:
        extrema, fill = (extrema,), (fill,)
    return all(low == high == value for (low, high), value in zip(extrema, fill, strict=True))


def _filled_run(img: Image.Image, row: int, fill: Any) -> int:
    """Length of the run of ``fill`` pixels at the right end of ``row``."""
    run = 0
    for x in range(img.width - 1, -1, -1):
        if img.getpixel((x, row)) != fill:
            break
        run += 1
    return run


def _mcu_height(img: Image.Image) -> int:
    """Height of a JPEG's block rows (8 × the largest vertical sampling factor)."""
    layers = getattr(img, "layer", None) or []
    factors = [layer[2] for layer in layers if len(layer) > 2]
    return 8 * max(factors, default=2)


def complete_height(img: Image.Image) -> int:
    """Return how many rows from the top hold decoded data (``img.height``: no strip).

    The fill colour is the bottom right pixel's; the strip is found by bisection (the
    rows below a filled row are filled too), then the partly decoded band above it goes.
    """
    fill = img.getpixel((img.width - 1, img.height - 1))
    if not _uniform(img, img.height - 1, fill):
        return img.height
    # rows high.. are all filled: find the smallest such row
    low, high = 0, img.height - 1
    while low < high:
        middle = (low + high) // 2
        if _uniform(img, middle, fill):
            high = middle
        else:
            low = middle + 1
    top = high
    if img.format == "JPEG":
        mcu = _mcu_height(img)
        top -= top % mcu
        if top > 0 and _filled_run(img, top - 1, fill) >= _JPEG_BLOCK:
            top -= mcu
    elif top > 0 and _filled_run(img, top - 1, fill) > 0:
        top -= 1  # a PNG row the file ended in
    return max(top, 0)


def _jpeg_options(img: Image.Image, *, cropped: bool) -> dict[str, Any]:
    options: dict[str, Any] = {"optimize": True}
    if cropped:
        options["quality"] = CROP_QUALITY
        sampling = JpegImagePlugin.get_sampling(img)
        if sampling != -1:
            options["subsampling"] = sampling
    else:
        options["quality"] = "keep"
    for key in ("exif", "icc_profile", "xmp", "comment", "dpi"):
        if key in img.info:
            options[key] = img.info[key]
    return options


def _png_options(img: Image.Image) -> dict[str, Any]:
    options: dict[str, Any] = {"optimize": False}
    text = getattr(img, "text", None) or {}
    if text:
        info = PngImagePlugin.PngInfo()
        for key, value in text.items():
            if value.isascii():
                info.add_text(key, value)
            else:
                info.add_itxt(key, value)
        options["pnginfo"] = info
    for key in ("icc_profile", "exif", "dpi", "transparency"):
        if key in img.info:
            options[key] = img.info[key]
    return options


def _check_strictly(path: Path) -> None:
    with strict_decoding(), Image.open(path) as img:
        img.load()


def repair_image(source: Path, target: Path, mode: RepairMode) -> Repaired:
    """Write the repaired ``source`` into the new file ``target`` (blocking).

    Raises :class:`NotTruncatedError` if ``source`` decodes strictly and
    :class:`RepairError` if it cannot be repaired; ``target`` is then not left behind.
    """
    try:
        _check_strictly(source)
    except OSError as exc:
        if not is_truncated_error(exc):
            raise RepairError(f"nicht lesbar: {exc}") from exc
    else:
        raise NotTruncatedError("die Datei ist nicht abgeschnitten")
    try:
        with tolerant_decoding(), Image.open(source) as img:
            if img.format not in {"JPEG", "PNG"}:
                raise RepairError(f"{img.format}-Dateien werden nicht repariert (nur JPEG, PNG)")
            img.load()
            result: Image.Image = img
            rows = img.height
            if mode is RepairMode.CROP:
                rows = complete_height(img)
                if rows == img.height:
                    raise RepairError(
                        "kein fehlender Streifen erkennbar (z. B. progressives JPEG): "
                        "nur neu schreiben möglich"
                    )
                if rows == 0:
                    raise RepairError("die Datei enthält keine lesbare Bildzeile")
                result = img.crop((0, 0, img.width, rows))
            cropped = img.height - rows
            options = (
                _jpeg_options(img, cropped=cropped > 0)
                if img.format == "JPEG"
                else _png_options(img)
            )
            with target.open("xb") as out:
                try:
                    result.save(out, img.format, **options)
                except (OSError, ValueError) as exc:
                    out.close()
                    target.unlink(missing_ok=True)
                    raise RepairError(f"kann nicht geschrieben werden: {exc}") from exc
    except RepairError:
        raise
    except FileExistsError:
        raise
    except OSError as exc:
        raise RepairError(str(exc)) from exc
    try:
        _check_strictly(target)
    except OSError as exc:
        target.unlink(missing_ok=True)
        raise RepairError(f"das Ergebnis ist nicht lesbar: {exc}") from exc
    return Repaired(result.width, result.height, cropped)
