"""Configuration loading for Apache-style key-value files and JSON files.

Apache-style syntax::

    # comment
    DatabaseUrl postgresql+asyncpg://yamm@localhost/yamm
    LogLevel    INFO

    <Upscaler>
        Binary  /opt/upscayl/upscayl-bin
        GpuId   0
    </Upscaler>

Repeated keys within the same section are collected into a list.
Sections may be nested and are returned as nested dictionaries.
"""

import json
import shlex
from pathlib import Path
from typing import Any

type ConfigDict = dict[str, Any]

APACHE_SUFFIXES = frozenset({".conf", ".cfg", ".apache"})


class ConfigError(ValueError):
    """Raised when a configuration file cannot be parsed."""


def _insert(target: ConfigDict, key: str, value: Any) -> None:
    """Insert ``value`` under ``key``, turning repeated keys into a list."""
    if key not in target:
        target[key] = value
        return
    existing = target[key]
    if isinstance(existing, list):
        existing.append(value)
    else:
        target[key] = [existing, value]


def parse_apache(text: str) -> ConfigDict:
    """Parse Apache-style key-value configuration text into a nested dict."""
    root: ConfigDict = {}
    stack: list[tuple[str, ConfigDict]] = [("", root)]

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue

        if line.startswith("</") and line.endswith(">"):
            name = line[2:-1].strip()
            if len(stack) == 1 or stack[-1][0] != name:
                raise ConfigError(f"line {lineno}: unexpected closing tag </{name}>")
            stack.pop()
            continue

        if line.startswith("<") and line.endswith(">"):
            name = line[1:-1].strip()
            if not name:
                raise ConfigError(f"line {lineno}: empty section name")
            section: ConfigDict = {}
            _insert(stack[-1][1], name, section)
            stack.append((name, section))
            continue

        try:
            parts = shlex.split(line, comments=True)
        except ValueError as exc:
            raise ConfigError(f"line {lineno}: {exc}") from exc
        if not parts:
            continue
        key, *values = parts
        _insert(stack[-1][1], key, " ".join(values))

    if len(stack) > 1:
        raise ConfigError(f"unclosed section <{stack[-1][0]}>")
    return root


def parse_json(text: str) -> ConfigDict:
    """Parse JSON configuration text; the top level must be an object."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(str(exc)) from exc
    if not isinstance(data, dict):
        raise ConfigError("JSON configuration must be an object at top level")
    return data


def load_config(path: Path) -> ConfigDict:
    """Load a configuration file, choosing the parser by file suffix."""
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return parse_json(text)
    if path.suffix.lower() in APACHE_SUFFIXES:
        return parse_apache(text)
    raise ConfigError(f"unsupported config format: {path.suffix!r}")
