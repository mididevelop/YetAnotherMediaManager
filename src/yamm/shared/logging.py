"""Centralized logging configuration."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FORMAT = "%(asctime)s level=%(levelname)s logger=%(name)s msg=%(message)s"


def configure_logging(
    level: int | str = logging.INFO,
    log_dir: Path | None = None,
    filename: str = "yamm.log",
) -> None:
    """Configure the root logger with console and optional rotating file output."""
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                log_dir / filename, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
            )
        )
    logging.basicConfig(level=level, format=LOG_FORMAT, handlers=handlers, force=True)


def get_logger(name: str) -> logging.Logger:
    """Return a logger in the ``yamm`` namespace."""
    return logging.getLogger(name if name.startswith("yamm") else f"yamm.{name}")
