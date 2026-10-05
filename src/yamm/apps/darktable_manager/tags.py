"""Tag hierarchy helpers: Darktable encodes hierarchy in the name (``a|b|c``)."""

from collections.abc import Iterable

from yamm.apps.darktable_manager.models import DtTag

INTERNAL_PREFIX = "darktable|"


def is_internal(path: str) -> bool:
    """Return whether ``path`` is one of Darktable's automatic tags."""
    return path == "darktable" or path.startswith(INTERNAL_PREFIX)


def complete_hierarchy(tags: Iterable[DtTag]) -> list[DtTag]:
    """Add missing parent levels (``id=None``) and return all tags sorted by path."""
    by_path = {tag.path: tag for tag in tags}
    for tag in list(by_path.values()):
        parts = tag.parts
        for depth in range(1, len(parts)):
            parent = "|".join(parts[:depth])
            by_path.setdefault(parent, DtTag(id=None, path=parent))
    return sorted(by_path.values(), key=lambda t: t.path.casefold())


def ancestors(path: str) -> list[str]:
    """Return the parent paths of ``path`` from the top level down."""
    parts = path.split("|")
    return ["|".join(parts[:i]) for i in range(1, len(parts))]
