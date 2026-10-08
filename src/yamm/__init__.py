"""YetAnotherMediaManager (YAMM) – media management toolkit."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("yamm")
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0+unknown"


def main() -> None:
    """Print the installed YAMM version (``yamm-version``)."""
    print(__version__)
