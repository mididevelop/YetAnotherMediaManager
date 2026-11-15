"""Tiny real PSD and PDF files for tests."""

import struct
from pathlib import Path

from PIL import Image


def make_psd(
    path: Path, size: tuple[int, int] = (40, 30), color: tuple[int, ...] = (200, 30, 30)
) -> Path:
    """Write an 8-bit RGB(A) Photoshop file without layers (only the composite image).

    ``color`` with four values adds an alpha channel.
    """
    width, height = size
    header = b"8BPS" + struct.pack(">H6xHIIHH", 1, len(color), height, width, 8, 3)
    sections = struct.pack(">III", 0, 0, 0)  # colour mode data, resources, layers
    planes = b"".join(bytes([value]) * (width * height) for value in color)
    path.write_bytes(header + sections + struct.pack(">H", 0) + planes)
    return path


def make_pdf(path: Path, pages: int = 2, size: tuple[int, int] = (300, 200)) -> Path:
    """Write a PDF with ``pages`` coloured pages (Pillow: ``size`` px at 72 dpi)."""
    colours = ["green", "blue", "red", "yellow"]
    images = [Image.new("RGB", size, colours[i % len(colours)]) for i in range(pages)]
    images[0].save(path, "PDF", resolution=72, save_all=True, append_images=images[1:])
    return path
