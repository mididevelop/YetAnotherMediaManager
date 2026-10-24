"""Export sets of AI generators that keep images, format variants and prompts apart.

Tornado and AIMG+ save one set of generated images as::

    <set>/img/NAME.jpg                                   (AIMG+)
    <set>/img/.jpeg/NAME.jpeg                            (Tornado)
    <set>/img/.png/NAME.png, <set>/img/.webp/NAME.webp   (the same image as PNG, WebP)
    <set>/mdata/.json/NAME.json, <set>/mdata/.txt/NAME.txt

Only one file per name goes into the catalog, JPEG first, then PNG, then WebP; the
others are its *variants*, shown as a hint on the catalog image. The prompt sidecars of
a set belong to the images of the whole set, not only to those of their own folder.
"""

from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from yamm.shared.files import is_image

IMAGE_DIR = "img"
META_DIR = "mdata"
#: hidden format folders below ``img`` that only hold variants (lower rank is preferred)
VARIANT_RANK = {".png": 1, ".webp": 2}

type _Listing = dict[str, list[Path]]


def export_set(folder: Path) -> Path | None:
    """Return the set folder if ``folder`` is an image or metadata folder of a set."""
    if folder.name in (IMAGE_DIR, META_DIR):
        return folder.parent
    if folder.name.startswith(".") and folder.parent.name in (IMAGE_DIR, META_DIR):
        return folder.parent.parent
    return None


def _with_hidden(base: Path) -> list[Path]:
    """Return ``base`` and its hidden sub-folders, if ``base`` exists (blocking)."""
    try:
        hidden = sorted(p for p in base.iterdir() if p.name.startswith(".") and p.is_dir())
    except OSError:
        return []
    return [base, *hidden]


def image_dirs(set_dir: Path) -> list[Path]:
    """Return the image folder of a set and its hidden format folders (blocking)."""
    return _with_hidden(set_dir / IMAGE_DIR)


def meta_dirs(set_dir: Path) -> list[Path]:
    """Return the metadata folder of a set and its hidden format folders (blocking)."""
    return _with_hidden(set_dir / META_DIR)


def set_dirs(set_dir: Path) -> list[Path]:
    """All image and metadata folders of a set (blocking)."""
    return [*image_dirs(set_dir), *meta_dirs(set_dir)]


def image_set(path: Path) -> Path | None:
    """Return the set of a file in its image folder (``img`` or a hidden one below)."""
    folder = path.parent
    if IMAGE_DIR not in (folder.name, folder.parent.name):
        return None
    return export_set(folder)


def rank(path: Path) -> int:
    """0 for a main image, higher for a variant format folder of a set."""
    if export_set(path.parent) is None:
        return 0
    return VARIANT_RANK.get(path.parent.name.lower(), 0)


def _listing(set_dir: Path) -> _Listing:
    """Return the image files of a set by lower-case name without extension (blocking)."""
    by_stem: _Listing = defaultdict(list)
    for folder in image_dirs(set_dir):
        try:
            files = [p for p in folder.iterdir() if is_image(p) and p.is_file()]
        except OSError:
            continue
        for path in files:
            by_stem[path.stem.casefold()].append(path)
    return by_stem


class _Sets:
    """Listings of the sets seen so far (one directory scan per set)."""

    def __init__(self) -> None:
        self._listings: dict[Path, _Listing] = {}

    def same_name(self, path: Path) -> list[Path] | None:
        """Files of ``path``'s set with its name, ``None`` outside of an image folder."""
        set_dir = image_set(path)
        if set_dir is None:
            return None
        if set_dir not in self._listings:
            self._listings[set_dir] = _listing(set_dir)
        return self._listings[set_dir].get(path.stem.casefold(), [])


def drop_variants(files: Iterable[Path]) -> tuple[list[Path], list[Path]]:
    """Split ``files`` into images to catalog and variants of a preferred file (blocking).

    The preferred file of the same set and name need not be among ``files``.
    """
    sets = _Sets()
    kept: list[Path] = []
    variants: list[Path] = []
    for path in files:
        own = rank(path)
        same = sets.same_name(path) if own else None
        if same and any(rank(other) < own for other in same):
            variants.append(path)
        else:
            kept.append(path)
    return kept, variants


def variants_of(paths: Iterable[Path]) -> dict[Path, list[Path]]:
    """Other files of the same set and name for each of ``paths`` that has some (blocking).

    Variants are ordered by preference (PNG before WebP).
    """
    sets = _Sets()
    found: dict[Path, list[Path]] = {}
    for path in paths:
        same = sets.same_name(path)
        if others := sorted((p for p in same or [] if p != path), key=lambda p: (rank(p), p)):
            found[path] = others
    return found


def superseded(paths: Iterable[Path]) -> list[Path]:
    """Return the variants among ``paths`` whose preferred file is among ``paths`` too."""
    best: dict[tuple[Path, str], int] = {}
    keyed: list[tuple[Path, tuple[Path, str], int]] = []
    for path in paths:
        if (set_dir := image_set(path)) is None:
            continue
        key, own = (set_dir, path.stem.casefold()), rank(path)
        keyed.append((path, key, own))
        best[key] = min(best.get(key, own), own)
    return [path for path, key, own in keyed if own > best[key]]
