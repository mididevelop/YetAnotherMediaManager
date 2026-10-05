"""Access to the Darktable library database (``library.db``, SQLite)."""

from pathlib import Path

DEFAULT_LIBRARY = Path.home() / ".config" / "darktable" / "library.db"
