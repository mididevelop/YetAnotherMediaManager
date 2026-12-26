"""Release YAMM: move "Unreleased" in CHANGELOG.md under a new version, commit, tag, push.

Usage (from the repository root)::

    uv run scripts/release.py minor -s "One line on what the release brings"
    uv run scripts/release.py 0.11.0 --dry-run

The version is given as ``major``/``minor``/``patch`` (bumped from the latest ``v*`` tag)
or spelled out. Before changing anything the script checks: branch ``main``, a clean
working tree, ``HEAD`` equal to ``origin/main``, a non-empty "Unreleased" section, a new
version above the latest tag, and a green CI run for ``HEAD`` (``gh``; ``--skip-ci`` to
skip). It then writes the CHANGELOG section and compare links, commits
"Release X.Y.Z", creates the annotated tag ``vX.Y.Z`` and, after a confirmation (``--yes``
answers it), pushes branch and tag atomically. The tag starts the image workflow (GHCR)
and the release workflow (GitHub Release from the CHANGELOG section).

Without GitHub Actions (queued runs, no minutes left) ``--build`` builds the YAMM image on
this computer after tagging (``docker compose --profile app build yamm`` with
``YAMM_VERSION``), and ``--up`` also restarts the ``yamm`` container with it. The image gets
the name ``YAMM_IMAGE`` from ``.env``; a later ``docker compose pull`` replaces it with the
one on GHCR.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
BRANCH = "main"
REMOTE = "origin"
CI_WORKFLOW = "ci.yml"
#: the image of this service is built by ``--build``
COMPOSE = ("docker", "compose", "--profile", "app")
SERVICE = "yamm"

_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_UNRELEASED_HEAD = "## [Unreleased]\n"
_UNRELEASED_LINK = re.compile(
    r"^\[Unreleased\]: (?P<base>\S+)/compare/(?P<prev>v\S+)\.\.\.HEAD$", re.M
)
#: longest summary line under a version heading (the CHANGELOG wraps at ~90)
SUMMARY_MAX = 90


class ReleaseError(Exception):
    """A check failed; nothing (more) is changed."""


def parse_version(text: str) -> tuple[int, int, int]:
    """``"0.10.2"`` -> ``(0, 10, 2)``; a leading ``v`` is allowed."""
    match = _VERSION.match(text.removeprefix("v"))
    if not match:
        raise ReleaseError(f"not a version (MAJOR.MINOR.PATCH): {text!r}")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def next_version(latest: str, wanted: str) -> str:
    """Return the version to release: ``wanted`` spelled out, or ``latest`` bumped by name."""
    major, minor, patch = parse_version(latest)
    match wanted:
        case "major":
            return f"{major + 1}.0.0"
        case "minor":
            return f"{major}.{minor + 1}.0"
        case "patch":
            return f"{major}.{minor}.{patch + 1}"
    if parse_version(wanted) <= (major, minor, patch):
        raise ReleaseError(f"{wanted} is not above the latest release {latest}")
    return wanted.removeprefix("v")


def section(changelog: str, name: str) -> str:
    """Return the body of the section ``## [name]`` (without its heading line)."""
    start = changelog.find(f"## [{name}]")
    if start < 0:
        raise ReleaseError(f"CHANGELOG.md has no '## [{name}]' section")
    body_start = changelog.find("\n", start) + 1
    end = changelog.find("\n## [", body_start)
    return changelog[body_start : end if end >= 0 else len(changelog)]


def release_changelog(
    changelog: str, version: str, date: datetime.date, summary: str | None
) -> str:
    """Return the CHANGELOG with "Unreleased" moved under ``version``, links updated."""
    if summary and (len(summary.strip()) > SUMMARY_MAX or "\n" in summary.strip()):
        raise ReleaseError(f"the summary must be one line of at most {SUMMARY_MAX} characters")
    if not section(changelog, "Unreleased").strip():
        raise ReleaseError("the 'Unreleased' section of CHANGELOG.md is empty")
    if f"## [{version}]" in changelog:
        raise ReleaseError(f"CHANGELOG.md already has a section for {version}")
    link = _UNRELEASED_LINK.search(changelog)
    if not link:
        raise ReleaseError("CHANGELOG.md has no '[Unreleased]: …/compare/vX.Y.Z...HEAD' link")

    heading = f"## [{version}] – {date.isoformat()}\n"
    if summary:
        heading += f"\n{summary.strip()}\n"
    text = changelog.replace(_UNRELEASED_HEAD, f"{_UNRELEASED_HEAD}\n{heading}", 1)
    base, prev = link["base"], link["prev"]
    return text.replace(
        link.group(0),
        f"[Unreleased]: {base}/compare/v{version}...HEAD\n"
        f"[{version}]: {base}/compare/{prev}...v{version}",
        1,
    )


def message(version: str, trailers: list[str]) -> str:
    """Return the commit and tag message: "Release X.Y.Z" plus the trailers."""
    text = f"Release {version}"
    return f"{text}\n\n" + "\n".join(trailers) if trailers else text


def git(*args: str) -> str:
    """Run git in the repository and return its stripped output."""
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise ReleaseError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def latest_tag() -> str:
    """Return the highest ``vX.Y.Z`` tag as a version (``0.0.0`` without one)."""
    tags = [tag for tag in git("tag", "--list", "v*").split() if _VERSION.match(tag[1:])]
    return max(tags, key=parse_version)[1:] if tags else "0.0.0"


def check_repository() -> str:
    """Check branch, working tree and remote; return the commit to release."""
    if (branch := git("branch", "--show-current")) != BRANCH:
        raise ReleaseError(f"on branch {branch!r}, releases are made from {BRANCH!r}")
    if dirty := git("status", "--porcelain"):
        raise ReleaseError(f"the working tree is not clean:\n{dirty}")
    git("fetch", "--quiet", "--tags", REMOTE, BRANCH)
    head, remote = git("rev-parse", "HEAD"), git("rev-parse", f"{REMOTE}/{BRANCH}")
    if head != remote:
        raise ReleaseError(f"HEAD differs from {REMOTE}/{BRANCH}: push or pull first")
    return head


def check_ci(commit: str) -> None:
    """Require a successful CI run for ``commit`` (GitHub CLI)."""
    try:
        result = subprocess.run(
            ["gh", "run", "list", "--commit", commit, "--workflow", CI_WORKFLOW,
             "--json", "status,conclusion,url", "--limit", "1"],
            cwd=ROOT, capture_output=True, text=True,
        )  # fmt: skip
    except FileNotFoundError:
        raise ReleaseError(
            "gh (GitHub CLI) not found; --skip-ci releases without the check"
        ) from None
    if result.returncode:
        raise ReleaseError(f"gh run list failed: {result.stderr.strip()}")
    runs = json.loads(result.stdout)
    if not runs:
        raise ReleaseError(f"no CI run for {commit[:7]} yet")
    run = runs[0]
    if run["status"] != "completed":
        raise ReleaseError(f"CI for {commit[:7]} is still {run['status']}: {run['url']}")
    if run["conclusion"] != "success":
        raise ReleaseError(f"CI for {commit[:7]} ended with {run['conclusion']}: {run['url']}")


def compose(*args: str, version: str) -> None:
    """Run ``docker compose --profile app`` with ``YAMM_VERSION`` (output to the terminal)."""
    command = [*COMPOSE, *args]
    env = os.environ | {"YAMM_VERSION": version}
    if subprocess.run(command, cwd=ROOT, env=env).returncode:
        raise ReleaseError(f"{' '.join(command)} failed")


def build_image(version: str, *, up: bool) -> None:
    """Build the YAMM image of ``version`` here; with ``up`` restart its container."""
    compose("build", SERVICE, version=version)
    if up:
        compose("up", "-d", SERVICE, version=version)


def main(argv: list[str] | None = None) -> int:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("version", help="major, minor, patch or X.Y.Z")
    parser.add_argument("-s", "--summary", help="one line under the version heading")
    parser.add_argument("--trailer", action="append", default=[],
                        help="line appended to commit and tag message (repeatable)")  # fmt: skip
    parser.add_argument("--dry-run", action="store_true", help="show the plan, change nothing")
    parser.add_argument("--skip-ci", action="store_true", help="do not require a green CI run")
    parser.add_argument("-y", "--yes", action="store_true", help="push without asking")
    parser.add_argument("--build", action="store_true",
                        help="build the YAMM image here after tagging")  # fmt: skip
    parser.add_argument("--up", action="store_true",
                        help="also restart the yamm container (implies --build)")  # fmt: skip
    args = parser.parse_args(argv)
    args.build = args.build or args.up

    try:
        commit = check_repository()
        latest = latest_tag()
        version = next_version(latest, args.version)
        tag = f"v{version}"
        if git("tag", "--list", tag):
            raise ReleaseError(f"tag {tag} exists already")
        if not args.skip_ci:
            check_ci(commit)
        if args.build and shutil.which(COMPOSE[0]) is None:
            raise ReleaseError(f"{COMPOSE[0]} not found: --build needs Docker")
        today = datetime.date.today()
        changelog = release_changelog(
            CHANGELOG.read_text(encoding="utf-8"), version, today, args.summary
        )
    except ReleaseError as exc:
        print(f"release: {exc}", file=sys.stderr)
        return 1

    print(f"{latest} -> {version} (commit {commit[:7]})\n")
    print(f"## [{version}] – {today.isoformat()}\n{section(changelog, version).rstrip()}\n")
    if args.build:
        steps = ["build", *(["up -d"] if args.up else [])]
        plan = " and ".join(f"{' '.join(COMPOSE)} {step} {SERVICE}" for step in steps)
        print(f"then: YAMM_VERSION={version} {plan}\n")
    if args.dry_run:
        print("dry run: nothing changed")
        return 0

    text = message(version, args.trailer)
    try:
        CHANGELOG.write_text(changelog, encoding="utf-8")
        git("commit", "--quiet", "-m", text, "--", CHANGELOG.name)
        git("tag", "-a", tag, "-m", text)
    except ReleaseError as exc:
        print(f"release: {exc}", file=sys.stderr)
        return 1
    print(f"committed and tagged {tag}")

    if not args.yes and input(f"push {BRANCH} and {tag} to {REMOTE}? [y/N] ").lower() != "y":
        print(f"not pushed; later: git push --atomic {REMOTE} {BRANCH} {tag}")
        print(f"undo: git tag -d {tag} && git reset --hard HEAD~1")
    else:
        try:
            git("push", "--atomic", REMOTE, BRANCH, tag)
        except ReleaseError as exc:
            print(f"release: {exc}", file=sys.stderr)
            return 1
        print(f"pushed {tag}; the image workflow builds it")
    if args.build:
        try:
            build_image(version, up=args.up)
        except ReleaseError as exc:
            print(f"release: {exc} (the release itself is done)", file=sys.stderr)
            return 1
        print(f"image {version} built here" + (", container restarted" if args.up else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
