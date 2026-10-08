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

Environment variables ``YAMM__<Section>__<Key>=value`` override single values (e.g.
``YAMM__Database__Url`` in a container); sections and keys match case-insensitively.
"""

import json
import logging
import os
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
    """Load a configuration file, choosing the parser by file suffix.

    The result carries :data:`BASE_DIR_KEY`, so :func:`resolve_path` can resolve relative
    paths independent of the working directory.
    """
    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix == ".json":
        config = parse_json(text)
    elif suffix in APACHE_SUFFIXES:
        config = parse_apache(text)
    else:
        raise ConfigError(f"unsupported config format: {path.suffix!r}")
    config[BASE_DIR_KEY] = str(base_dir_for(path))
    log.info("config loaded from %s", path.resolve())
    return apply_env_overrides(config)


#: prefix of environment variables overriding config values (see the module docstring)
ENV_PREFIX = "YAMM__"


def apply_env_overrides(config: ConfigDict, environ: dict[str, str] | None = None) -> ConfigDict:
    """Set the values of ``YAMM__<Section>__<Key>`` variables in ``config`` (in place)."""
    environ = dict(os.environ) if environ is None else environ
    for name, value in sorted(environ.items()):
        if not name.startswith(ENV_PREFIX) or len(name) == len(ENV_PREFIX):
            continue
        *sections, key = name[len(ENV_PREFIX) :].split("__")
        target = config
        for section in sections:
            existing = next((k for k in target if k.lower() == section.lower()), section)
            if not isinstance(target.get(existing), dict):
                target[existing] = {}
            target = target[existing]
        target[next((k for k in target if k.lower() == key.lower()), key)] = value
        log.info("config value %s set from the environment", name)
    return config


DEFAULT_CONFIG_PATH = Path("config/yamm.conf")
#: names looked for in a ``config/`` folder, the first one found wins
CONFIG_NAMES = ("yamm.json", "yamm.conf")

#: Key added by :func:`load_config`: directory that relative paths in the config refer to.
BASE_DIR_KEY = "_base_dir"

#: Repository root of a ``src/`` layout checkout (``src/yamm/shared/config.py`` → root).
PROJECT_ROOT = Path(__file__).resolve().parents[3]

log = logging.getLogger("yamm.config")


def config_in(directory: Path) -> Path | None:
    """Return ``yamm.json`` or ``yamm.conf`` in ``directory`` (``None`` if neither exists).

    With both present ``yamm.json`` is used, with a warning.
    """
    found = [directory / name for name in CONFIG_NAMES if (directory / name).is_file()]
    if len(found) > 1:
        log.warning("both %s exist; using %s", " and ".join(map(str, found)), found[0])
    return found[0] if found else None


def config_path() -> Path:
    """Return the active config file, independent of the working directory.

    Order: ``$YAMM_CONFIG`` (a file, or a folder holding ``yamm.json``/``yamm.conf``);
    ``config/yamm.json`` or ``config/yamm.conf`` in the working directory or one of its
    parents; the same in the project the package was installed from.
    """
    if env := os.environ.get("YAMM_CONFIG"):
        path = Path(env).expanduser().resolve()
        if path.is_dir():
            return config_in(path) or path / DEFAULT_CONFIG_PATH.name
        return path
    cwd = Path.cwd()
    for directory in (cwd, *cwd.parents):
        if (found := config_in(directory / DEFAULT_CONFIG_PATH.parent)) is not None:
            return found
    return config_in(PROJECT_ROOT / "config") or PROJECT_ROOT / DEFAULT_CONFIG_PATH


def base_dir_for(path: Path) -> Path:
    """Return the directory relative config paths refer to (``config/`` → its parent)."""
    path = path.resolve()
    return path.parent.parent if path.parent.name == "config" else path.parent


def base_dir(config: ConfigDict) -> Path:
    """Return the base directory of a loaded config (project root if unknown)."""
    return Path(config.get(BASE_DIR_KEY) or PROJECT_ROOT)


def resolve_path(config: ConfigDict, raw: str | Path) -> Path:
    """Expand ``~`` and make a config path absolute relative to the config's base."""
    path = Path(raw).expanduser()
    return path if path.is_absolute() else base_dir(config) / path


def load_default_config() -> ConfigDict:
    """Load the active config file; warn and use the defaults if there is none."""
    path = config_path()
    if path.is_file():
        return load_config(path)
    log.warning("no config file found (looked for %s); using defaults", path)
    return apply_env_overrides({BASE_DIR_KEY: str(PROJECT_ROOT)})


def as_list(value: Any) -> list[Any]:
    """Normalise a config value that may be given once or repeated into a list."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def as_bool(value: Any, default: bool = False) -> bool:
    """Interpret config flags such as ``true``/``yes``/``on``/``1``."""
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}
