"""Helpers shared by the series modules."""

import re
from datetime import datetime

#: rows per statement when many ids are queried or updated
CHUNK = 5000


def natural_key(name: str) -> list[tuple[int, int, str]]:
    """Return a sort key of ``name`` that compares digit runs as numbers (p2 < p10)."""
    return [
        (0, int(part), part) if part.isdigit() else (1, 0, part.lower())
        for part in re.split(r"(\d+)", name)
        if part
    ]


class SeriesError(ValueError):
    """A series operation that cannot be done (unknown series, too few images, …)."""


def when_text(moment: datetime | None, pattern: str = "%d.%m.%Y %H:%M:%S") -> str:
    """Return ``moment`` formatted for a series name (``ohne Datum`` without one)."""
    return moment.strftime(pattern) if moment else "ohne Datum"
