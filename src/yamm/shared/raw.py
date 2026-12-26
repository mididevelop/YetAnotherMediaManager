"""Camera RAW files: embedded preview, size and EXIF data (optional extra ``raw``).

YAMM never develops RAW files for real and never writes into them. The picture shown is
the JPEG preview the camera embedded; only if there is none (or it is too small) the
file is developed at half size with the camera's white balance (LibRaw via ``rawpy``).
Camera, lens, exposure and capture date come from ``exifread``; formats it cannot parse
(e.g. CR3) fall back to the EXIF block of the embedded preview.
"""

import importlib.util
import io
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from PIL import Image

from yamm.shared.exif import exif_camera, exif_date, exif_gps, lens_name, location_fields
from yamm.shared.files import is_raw
from yamm.shared.geo import altitude_of, from_dms, point_or_none
from yamm.shared.logging import get_logger

if TYPE_CHECKING:
    import rawpy

log = get_logger(__name__)

RAW_MISSING: Final = "RAW files need the raw extra: uv sync --extra raw"
#: an embedded preview at least this long (longest side) is used for the display copy
MIN_DISPLAY_PREVIEW: Final = 2048

#: LibRaw's ``sizes.flip`` → how to turn the (unrotated) preview upright
_FLIP: Final = {
    3: Image.Transpose.ROTATE_180,
    5: Image.Transpose.ROTATE_90,  # 90° counter-clockwise
    6: Image.Transpose.ROTATE_270,  # 90° clockwise
}


#: suffixes of the JPEG a camera writes next to a RAW file (the companion)
COMPANION_SUFFIXES: Final = frozenset({".jpg", ".jpeg"})


class RawError(OSError):
    """A RAW file that cannot be read (or the ``raw`` extra is not installed)."""


@dataclass(frozen=True, slots=True)
class RawInfo:
    """Size of the developed picture (upright), capture date and camera of a RAW file."""

    width: int
    height: int
    taken_at: datetime | None
    #: same keys as :func:`yamm.shared.exif.exif_camera` and :func:`~yamm.shared.exif.exif_gps`
    camera: dict[str, object]


def raw_installed() -> bool:
    """Whether ``rawpy`` and ``exifread`` are importable (the ``raw`` extra)."""
    return all(importlib.util.find_spec(name) is not None for name in ("rawpy", "exifread"))


def libraw_version() -> str | None:
    """Version of the LibRaw ``rawpy`` brings (``None`` without the ``raw`` extra)."""
    if not raw_installed():
        return None
    import rawpy  # noqa: PLC0415 - optional extra

    return ".".join(str(part) for part in rawpy.libraw_version)


def reads_raw(feature: bool) -> bool:
    """Whether RAW files count as media: the catalog has ``raw`` and the extra is there."""
    return feature and raw_installed()


def _require() -> None:
    if not raw_installed():
        raise RawError(RAW_MISSING)


def _open(path: Path) -> rawpy.RawPy:
    import rawpy  # noqa: PLC0415 - optional extra

    try:
        return rawpy.imread(str(path))
    except (rawpy.LibRawError, ValueError) as exc:
        raise RawError(f"cannot read {path.name}: {type(exc).__name__}: {exc}") from exc


#: how far a preview's aspect ratio may differ from the picture's (rounding, borders)
_SHAPE_TOLERANCE: Final = 0.03


def _upright(picture: Image.Image, flip: int) -> Image.Image:
    """Turn ``picture`` by LibRaw's ``flip`` and drop its own EXIF (no second turn).

    Takes ``picture`` over: it is returned itself if nothing is turned, else closed.
    """
    method = _FLIP.get(flip)
    if method is None:
        picture.load()
        turned = picture
    else:
        with picture:
            turned = picture.transpose(method)
    turned.info.pop("exif", None)
    return turned


def _preview(raw: rawpy.RawPy) -> Image.Image | None:
    """Open the embedded preview as stored (not turned); ``None`` if there is none.

    A JPEG preview is only opened (header and EXIF read, pixels not yet decoded), so
    ``draft`` can still decode it at a reduced scale.
    """
    import rawpy  # noqa: PLC0415

    try:
        thumb = raw.extract_thumb()
    except rawpy.LibRawNoThumbnailError, rawpy.LibRawUnsupportedThumbnailError:
        return None
    except rawpy.LibRawError:
        return None
    try:
        data = thumb.data  # JPEG bytes or a bitmap array
        if isinstance(data, bytes):
            return Image.open(io.BytesIO(data)) if thumb.format == rawpy.ThumbFormat.JPEG else None
        return Image.fromarray(data)
    except OSError, ValueError:
        return None


def _develop(raw: rawpy.RawPy, path: Path) -> Image.Image:
    """Develop at half size with the camera's white balance (turned upright by LibRaw)."""
    import rawpy  # noqa: PLC0415

    try:
        pixels = raw.postprocess(half_size=True, use_camera_wb=True, output_bps=8)
    except rawpy.LibRawError as exc:
        raise RawError(f"cannot develop {path.name}: {type(exc).__name__}: {exc}") from exc
    return Image.fromarray(pixels)


def _same_shape(preview: Image.Image, raw: rawpy.RawPy) -> bool:
    """Whether ``preview`` shows the whole picture, not a crop of it.

    Some cameras embed a 16:9 preview of a 3:2 picture (Sony: 1920×1080 for TV sets);
    such a crop must not become the thumbnail.
    """
    width, height = raw.sizes.width, raw.sizes.height
    if not width or not height or not preview.height:
        return True
    ratio = (preview.width / preview.height) / (width / height)
    return abs(ratio - 1) <= _SHAPE_TOLERANCE


def _draft(preview: Image.Image, min_size: int) -> None:
    """Let a JPEG preview decode at the smallest scale whose longest side is ``min_size``."""
    longest = max(preview.size)
    if longest <= min_size:
        return
    box = (
        max(1, preview.width * min_size // longest),
        max(1, preview.height * min_size // longest),
    )
    preview.draft("RGB", box)


def raw_picture(path: Path, min_size: int = 0) -> Image.Image:
    """Return the embedded preview (upright), else the picture developed at half size.

    The preview is used if its longest side is at least ``min_size`` and it has the
    picture's aspect ratio (not a crop, see :func:`_same_shape`). A JPEG preview much
    bigger than ``min_size`` is decoded at a reduced scale (``draft``: 1/2, 1/4 or 1/8,
    its longest side still at least ``min_size``), which saves most of the memory for
    thumbnails; ``min_size=0`` decodes it whole. Blocking; raises
    ``RawError`` if the file cannot be read. The result is an independent image: use it
    in a ``with`` block like :func:`yamm.shared.video.poster_frame`.
    """
    _require()
    with _open(path) as raw:
        flip = raw.sizes.flip
        preview = _preview(raw)
        if (
            preview is not None
            and max(preview.size) >= max(min_size, 1)
            and _same_shape(preview, raw)
        ):
            if min_size > 0:
                _draft(preview, min_size)
            try:
                return _upright(preview, flip)
            except OSError, ValueError:  # the preview's data is broken: develop
                preview.close()
                log.debug("broken preview in %s, developing it", path.name)
        elif preview is not None:
            preview.close()
        return _develop(raw, path)


def _number(value: Any) -> float | None:
    if isinstance(value, list | tuple):
        value = value[0] if value else None
    try:
        number = float(value)
    except TypeError, ValueError, ZeroDivisionError:
        return None
    return number if number > 0 else None


def _text(value: Any) -> str | None:
    text = str(value).strip().strip("\x00").strip() if value is not None else ""
    return text or None


def _date(value: Any) -> datetime | None:
    """Parse an EXIF date: ``2026:05:04 12:30:15`` (or with dashes, as exifread gives it)."""
    text = _text(value)
    if text is None:
        return None
    try:
        return datetime.strptime(text[:19].replace("-", ":", 2), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def _exifread(path: Path) -> tuple[datetime | None, dict[str, object]]:
    """Capture date and camera read by ``exifread`` (empty values if it cannot parse)."""
    import exifread  # noqa: PLC0415 - optional extra

    try:
        with path.open("rb") as file:
            tags = exifread.process_file(
                file, details=False, extract_thumbnail=False, builtin_types=True
            )
    except Exception:  # noqa: BLE001 - exifread raises anything on unknown formats
        tags = {}
    exposure = _number(tags.get("EXIF ExposureTime"))
    aperture = _number(tags.get("EXIF FNumber"))
    iso = _number(tags.get("EXIF ISOSpeedRatings") or tags.get("EXIF PhotographicSensitivity"))
    focal = _number(tags.get("EXIF FocalLength"))
    camera: dict[str, object] = {
        "camera_maker": _text(tags.get("Image Make")),
        "camera_model": _text(tags.get("Image Model")),
        "lens": lens_name(
            _text(tags.get("EXIF LensModel")),
            _text(tags.get("EXIF LensMake")),
            tags.get("EXIF LensSpecification"),
        ),
        "exposure_time": round(exposure, 6) if exposure else None,
        "aperture": round(aperture, 2) if aperture else None,
        "iso": round(iso) if iso else None,
        "focal_length": round(focal, 1) if focal else None,
        **location_fields(
            point_or_none(
                from_dms(tags.get("GPS GPSLatitude"), tags.get("GPS GPSLatitudeRef")),
                from_dms(tags.get("GPS GPSLongitude"), tags.get("GPS GPSLongitudeRef")),
                altitude_of(tags.get("GPS GPSAltitude"), tags.get("GPS GPSAltitudeRef")),
            )
        ),
    }
    taken = _date(tags.get("EXIF DateTimeOriginal")) or _date(tags.get("Image DateTime"))
    return taken, camera


def read_raw(path: Path) -> RawInfo:
    """Read size, capture date and camera of a RAW file (blocking; ``RawError`` if unreadable)."""
    _require()
    with _open(path) as raw:
        sizes = raw.sizes
        width, height = sizes.width, sizes.height
        if sizes.flip in (5, 6):
            width, height = height, width
        preview = _preview(raw)
    taken, camera = _exifread(path)
    if preview is not None:
        with preview:  # e.g. CR3: exifread cannot parse it, the preview's EXIF fills in
            if taken is None:
                taken = exif_date(preview)
            for key, value in exif_camera(preview).items():
                if camera.get(key) is None:
                    camera[key] = value
            if camera.get("gps_latitude") is None:  # the position only as a whole
                camera |= exif_gps(preview)
    return RawInfo(width, height, taken, camera)


def is_companion_candidate(path: Path) -> bool:
    """Whether ``path`` could be the JPEG of a RAW+JPEG pair (by its suffix)."""
    return path.suffix.lower() in COMPANION_SUFFIXES


@dataclass(frozen=True, slots=True)
class Pairing:
    """RAW+JPEG pairs among some files: ``pairs`` maps each RAW file to its JPEG."""

    pairs: dict[Path, Path] = field(default_factory=dict)
    #: ``folder/name`` (lower case) with more than one RAW file or JPEG: no pair
    ambiguous: list[str] = field(default_factory=list)

    @property
    def companions(self) -> set[Path]:
        """The JPEGs of the pairs."""
        return set(self.pairs.values())


def pair_companions(files: Iterable[Path]) -> Pairing:
    """Pair each RAW file with the JPEG of the same name in the same folder.

    Names are compared ignoring case (``IMG_0042.CR3`` and ``IMG_0042.JPG``). A name with
    several RAW files or several JPEGs gives no pair (``ambiguous``); its files stay
    single, like a JPEG without RAW file.
    """
    groups: defaultdict[tuple[Path, str], tuple[list[Path], list[Path]]] = defaultdict(
        lambda: ([], [])
    )
    for path in files:
        if is_raw(path):
            groups[path.parent, path.stem.casefold()][0].append(path)
        elif is_companion_candidate(path):
            groups[path.parent, path.stem.casefold()][1].append(path)
    pairing = Pairing()
    for (folder, name), (raws, jpegs) in sorted(groups.items()):
        if not raws or not jpegs:
            continue
        if len(raws) == 1 and len(jpegs) == 1:
            pairing.pairs[raws[0]] = jpegs[0]
        else:
            pairing.ambiguous.append(f"{folder / name}")
    return pairing
