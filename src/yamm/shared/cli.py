"""Command line helpers shared by all ``yamm-*`` entry points."""

import functools
import sys
from collections.abc import Callable

from sqlalchemy.exc import SQLAlchemyError

from yamm.shared.config import ConfigError
from yamm.shared.logging import get_logger

log = get_logger(__name__)

EXIT_INTERRUPTED = 130


def friendly_errors[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Turn ordinary failures of an entry point into one message and exit code 1.

    Configuration, file system, network and database errors are expected in daily use
    (a wrong path, a missing variable, the database being down); they print a single
    line instead of a traceback (details at debug level). Programming errors still
    raise, and Ctrl+C ends quietly.
    """

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except KeyboardInterrupt:
            raise SystemExit(EXIT_INTERRUPTED) from None
        except (ConfigError, OSError, SQLAlchemyError) as exc:
            log.debug("entry point failed", exc_info=True)
            kind = type(exc).__name__ if not isinstance(exc, ConfigError) else "Konfiguration"
            print(f"Fehler ({kind}): {exc}", file=sys.stderr)
            raise SystemExit(1) from None

    return wrapper
