"""Darktable XMP sidecar file access."""

from pathlib import Path


def sidecar_path(image: Path) -> Path:
    """Return the Darktable sidecar path for ``image`` (``photo.jpg.xmp``)."""
    return image.with_name(f"{image.name}.xmp")
