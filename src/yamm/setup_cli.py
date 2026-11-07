"""``yamm-setup``: write this computer's config files from the templates in ``setup/``.

``setup/`` holds neutral templates without paths of one computer: ``common/`` for
everything shared, ``linux/`` and ``windows-wsl/`` for what differs (media, Darktable,
Upscayl, Docker mounts), using ``${HOME}`` and ``${USERPROFILE}`` instead of user names.
This command writes

* ``config/yamm.json`` – ``common/yamm.json`` merged with the platform's ``yamm.json``,
* ``.env`` – ``common/.env`` with your user and group id,
* ``docker-compose.override.yml`` – the platform's mounts,

and creates ``var/`` and ``darktable/`` (Docker would create missing ones as root).
Existing files are kept unless ``--force`` (which saves them as ``*.bak`` first). It then
checks that every ``${…}`` resolves and every mounted folder exists.
"""

import argparse
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from yamm.shared.cli import friendly_errors
from yamm.shared.config import PROJECT_ROOT, ConfigError, expand_config, expand_vars

PLATFORMS = ("linux", "windows-wsl")
#: how Windows hands its profile folder to WSL (run in Windows, then ``wsl --shutdown``)
WSLENV_HINT = "setx WSLENV USERPROFILE/p"
#: ``- source:target[:ro]`` entries of a compose file's ``volumes:`` list
_MOUNT = re.compile(r"^\s*-\s+(?P<spec>[^#\s].*?)\s*(?:#.*)?$")


def _source(spec: str) -> str:
    """Return the host part of ``source:target[:mode]`` (colons inside ``${…}`` belong to it)."""
    depth = 0
    for i, char in enumerate(spec):
        if spec.startswith("${", i):
            depth += 1
        elif char == "}" and depth:
            depth -= 1
        elif char == ":" and not depth:
            return spec[:i]
    return spec


@dataclass
class SetupResult:
    """What :func:`install` wrote, kept and found worth a warning."""

    written: list[Path] = field(default_factory=list)
    kept: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """Merge ``extra`` into a copy of ``base``: sections recursively, other values replaced."""
    merged = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _env_file(template: str, uid: int, gid: int) -> str:
    text = re.sub(r"(?m)^YAMM_UID=.*$", f"YAMM_UID={uid}", template)
    return re.sub(r"(?m)^YAMM_GID=.*$", f"YAMM_GID={gid}", text)


def _mount_sources(compose: str, environ: dict[str, str]) -> list[str]:
    """Return the host folders a compose file mounts, with ``${…}`` expanded."""
    sources = []
    volumes_indent: int | None = None  # inside a volumes: list
    for line in compose.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if stripped == "volumes:":
            volumes_indent = indent
            continue
        if volumes_indent is not None and indent <= volumes_indent:
            volumes_indent = None
        if volumes_indent is None or (match := _MOUNT.match(line)) is None:
            continue
        # compose's ${VAR:?message} means "required": the same as a plain ${VAR} here
        raw = re.sub(r"\$\{(\w+):\?[^}]*\}", r"${\1}", _source(match["spec"].strip('"')))
        sources.append(expand_vars(raw, environ, "docker-compose.override.yml"))
    return sources


def install(
    platform: str,
    root: Path = PROJECT_ROOT,
    *,
    force: bool = False,
    environ: dict[str, str] | None = None,
    uid: int | None = None,
    gid: int | None = None,
) -> SetupResult:
    """Write the config files of ``platform`` into the project ``root`` (see module doc)."""
    if platform not in PLATFORMS:
        raise ValueError(f"unknown platform {platform!r} (one of {', '.join(PLATFORMS)})")
    env = dict(os.environ) if environ is None else environ
    templates = root / "setup"
    result = SetupResult()

    config = merge(
        json.loads((templates / "common" / "yamm.json").read_text()),
        json.loads((templates / platform / "yamm.json").read_text()),
    )
    compose = (templates / platform / "docker-compose.override.yml").read_text()
    files = {
        root / "config" / "yamm.json": json.dumps(config, indent=2, ensure_ascii=False) + "\n",
        root / ".env": _env_file(
            (templates / "common" / ".env").read_text(),
            os.getuid() if uid is None else uid,
            os.getgid() if gid is None else gid,
        ),
        root / "docker-compose.override.yml": compose,
    }
    for path, text in files.items():
        if path.exists() and not force:
            result.kept.append(path)
            continue
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        result.written.append(path)
    for folder in ("var", "darktable"):
        (root / folder).mkdir(exist_ok=True)

    if platform == "windows-wsl" and not env.get("USERPROFILE"):
        result.warnings.append(
            f"USERPROFILE is not set in WSL: run `{WSLENV_HINT}` in Windows, then "
            "`wsl --shutdown` and open WSL again"
        )
    try:
        expand_config(json.loads(json.dumps(config)), env)
        missing = [s for s in _mount_sources(compose, env) if not Path(s).is_dir()]
    except ConfigError as exc:
        result.warnings.append(str(exc))
    else:
        result.warnings += [
            f"mounted folder {s} does not exist: create it or change "
            "docker-compose.override.yml (Docker would create it as root)"
            for s in missing
        ]
    return result


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(
        description="Write config/yamm.json, .env and docker-compose.override.yml "
        "from the templates in setup/."
    )
    parser.add_argument("platform", choices=PLATFORMS)
    parser.add_argument(
        "--force", action="store_true", help="replace existing files (kept as *.bak)"
    )
    args = parser.parse_args(argv)
    result = install(args.platform, force=args.force)
    for path in result.written:
        print(f"written: {path.relative_to(PROJECT_ROOT)}")
    for path in result.kept:
        print(f"kept (exists, --force replaces it): {path.relative_to(PROJECT_ROOT)}")
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    print("next: check the files, then see setup/README.md")
