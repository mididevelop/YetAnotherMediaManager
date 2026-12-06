"""Tiny real camera RAW files (DNG) for tests; reading them needs the ``raw`` extra.

A DNG is a TIFF: IFD 0 holds the camera data and (with ``preview``) an embedded JPEG
preview like a camera writes one; the Bayer mosaic lies in a sub-IFD then, otherwise
in IFD 0 itself.
"""

import io
import struct
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

_BYTE, _ASCII, _SHORT, _LONG, _RATIONAL, _SRATIONAL = 1, 2, 3, 4, 5, 10
_FORMATS = {_BYTE: "B", _SHORT: "H", _LONG: "I"}
_SIZE = {_BYTE: 1, _ASCII: 1, _SHORT: 2, _LONG: 4, _RATIONAL: 8, _SRATIONAL: 8}

#: tags whose LONG values are offsets to fill in when the file is laid out
_STRIP_OFFSETS, _SUB_IFDS, _EXIF_IFD = 273, 330, 34665


@dataclass
class _Ifd:
    entries: dict[int, tuple[int, list[object] | str]] = field(default_factory=dict)
    strip: bytes = b""

    def add(self, tag: int, kind: int, values: list[object] | str) -> None:
        """Set ``tag`` (replacing an earlier value)."""
        self.entries[tag] = (kind, values)


def _pack(kind: int, values: list[object] | str) -> bytes:
    if kind == _ASCII:
        return str(values).encode() + b"\0"
    if kind in (_RATIONAL, _SRATIONAL):
        code = "i" if kind == _SRATIONAL else "I"
        return b"".join(struct.pack(f"<{code}{code}", n, d) for n, d in values)  # type: ignore[misc]
    return struct.pack(f"<{len(values)}{_FORMATS[kind]}", *values)


def _count(kind: int, values: list[object] | str) -> int:
    return len(str(values)) + 1 if kind == _ASCII else len(values)


def _block_size(ifd: _Ifd) -> int:
    extra = sum(
        len(packed) + len(packed) % 2
        for packed in (_pack(k, v) for k, v in ifd.entries.values())
        if len(packed) > 4
    )
    return 2 + 12 * len(ifd.entries) + 4 + extra


def _write_tiff(ifds: list[_Ifd], links: list[tuple[int, int, list[int]]]) -> bytes:
    """Lay out IFDs (the first is IFD 0) and their strips.

    ``links``: ``(ifd, tag, target ifds)``, offset tags such as SubIFDs and ExifIFD.
    """
    for ifd in ifds:  # placeholders: every offset tag has its final size from the start
        ifd.add(_STRIP_OFFSETS, _LONG, [0])
        ifd.add(279, _LONG, [len(ifd.strip)])
    for index, tag, targets in links:
        ifds[index].add(tag, _LONG, [0] * len(targets))
    offsets, position = [], 8
    for ifd in ifds:
        size = _block_size(ifd)
        offsets.append(position)
        position += size + size % 2
    for ifd in ifds:
        ifd.add(_STRIP_OFFSETS, _LONG, [position])
        position += len(ifd.strip) + len(ifd.strip) % 2
    for index, tag, targets in links:
        ifds[index].add(tag, _LONG, [offsets[t] for t in targets])
    out = bytearray(b"II*\0" + struct.pack("<I", offsets[0]))
    for index, ifd in enumerate(ifds):
        assert len(out) == offsets[index]
        entries = sorted(ifd.entries.items())
        data_at = offsets[index] + 2 + 12 * len(entries) + 4
        head, data = bytearray(struct.pack("<H", len(entries))), bytearray()
        for tag, (kind, values) in entries:
            packed = _pack(kind, values)
            head += struct.pack("<HHI", tag, kind, _count(kind, values))
            if len(packed) <= 4:
                head += packed.ljust(4, b"\0")
            else:
                head += struct.pack("<I", data_at + len(data))
                data += packed + b"\0" * (len(packed) % 2)
        head += struct.pack("<I", 0)  # no chained IFD
        out += head + data
        out += b"\0" * (len(out) % 2)
    for ifd in ifds:
        out += ifd.strip + b"\0" * (len(ifd.strip) % 2)
    return bytes(out)


def make_dng(
    path: Path,
    *,
    size: tuple[int, int] = (64, 48),
    preview: tuple[int, int] | None = (64, 48),
    orientation: int = 1,
    camera: str = "Testcam",
    taken: datetime = datetime(2026, 5, 4, 12, 30, 15),
    lens: str | None = "YAMM 50mm F2.8",
) -> Path:
    """Write a small DNG: a red-ish Bayer mosaic, EXIF data and maybe a JPEG preview.

    ``preview`` is the size of the embedded JPEG (``None``: no preview); ``orientation``
    is the TIFF/EXIF orientation (6: the camera was turned clockwise). Without ``lens``
    the file has no ``LensModel``, only a ``LensSpecification`` (105 mm, f/1.4), like a
    manual lens on a Nikon Z.
    """
    width, height = size
    # RGGB mosaic, 12 bit: red bright, green middle, blue dark
    pattern = ((3000, 1500), (1500, 400))
    mosaic = struct.pack(
        f"<{width * height}H",
        *(pattern[y % 2][x % 2] for y in range(height) for x in range(width)),
    )
    raw = _Ifd(strip=mosaic)
    raw.add(254, _LONG, [0])
    raw.add(256, _LONG, [width])
    raw.add(257, _LONG, [height])
    raw.add(258, _SHORT, [16])
    raw.add(259, _SHORT, [1])
    raw.add(262, _SHORT, [32803])  # CFA
    raw.add(277, _SHORT, [1])
    raw.add(278, _LONG, [height])
    raw.add(284, _SHORT, [1])
    raw.add(33421, _SHORT, [2, 2])  # CFARepeatPatternDim
    raw.add(33422, _BYTE, [0, 1, 1, 2])  # CFAPattern RGGB
    raw.add(50714, _LONG, [0])  # BlackLevel
    raw.add(50717, _LONG, [4095])  # WhiteLevel

    camera_tags = _Ifd()
    camera_tags.add(271, _ASCII, "YAMM")
    camera_tags.add(272, _ASCII, camera)
    camera_tags.add(274, _SHORT, [orientation])
    camera_tags.add(306, _ASCII, taken.strftime("%Y:%m:%d %H:%M:%S"))
    camera_tags.add(50706, _BYTE, [1, 4, 0, 0])  # DNGVersion
    camera_tags.add(50707, _BYTE, [1, 1, 0, 0])  # DNGBackwardVersion
    camera_tags.add(50708, _ASCII, f"YAMM {camera}")
    identity = [(1, 1), (0, 1), (0, 1), (0, 1), (1, 1), (0, 1), (0, 1), (0, 1), (1, 1)]
    camera_tags.add(50721, _SRATIONAL, identity)  # ColorMatrix1
    camera_tags.add(50728, _RATIONAL, [(1, 2), (1, 1), (1, 2)])  # AsShotNeutral
    camera_tags.add(50778, _SHORT, [21])  # CalibrationIlluminant1: D65

    exif = _Ifd()
    exif.add(33434, _RATIONAL, [(1, 250)])  # ExposureTime
    exif.add(33437, _RATIONAL, [(28, 10)])  # FNumber
    exif.add(34855, _SHORT, [400])  # ISO
    exif.add(36867, _ASCII, taken.strftime("%Y:%m:%d %H:%M:%S"))
    exif.add(37386, _RATIONAL, [(50, 1)])  # FocalLength
    if lens is not None:
        exif.add(42036, _ASCII, lens)  # LensModel
    else:  # LensSpecification: focal lengths, smallest f-numbers
        exif.add(42034, _RATIONAL, [(105, 1), (105, 1), (14, 10), (14, 10)])

    if preview is None:
        raw.entries.update(camera_tags.entries)
        ifds, links = [raw, exif], [(0, _EXIF_IFD, [1])]
    else:
        buffer = io.BytesIO()
        Image.new("RGB", preview, (40, 90, 200)).save(buffer, "JPEG")  # blue: camera's JPEG
        ifd0 = _Ifd(strip=buffer.getvalue())
        ifd0.entries.update(camera_tags.entries)
        ifd0.add(254, _LONG, [1])  # reduced resolution
        ifd0.add(256, _LONG, [preview[0]])
        ifd0.add(257, _LONG, [preview[1]])
        ifd0.add(258, _SHORT, [8, 8, 8])
        ifd0.add(259, _SHORT, [7])  # JPEG
        ifd0.add(262, _SHORT, [6])  # YCbCr
        ifd0.add(277, _SHORT, [3])
        ifd0.add(278, _LONG, [preview[1]])
        ifd0.add(284, _SHORT, [1])
        ifds, links = [ifd0, raw, exif], [(0, _SUB_IFDS, [1]), (0, _EXIF_IFD, [2])]
    path.write_bytes(_write_tiff(ifds, links))
    return path


def require_raw() -> None:
    """Skip the test without the ``raw`` extra."""
    pytest.importorskip("rawpy")
    pytest.importorskip("exifread")
