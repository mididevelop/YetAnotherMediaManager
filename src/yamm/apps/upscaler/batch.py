"""Upscale many images one after another (the GPU handles one image at a time).

:func:`plan_batch` decides the output file of every input; :func:`run_batch_async`
(server) and :func:`run_batch` (CLI) then work through the pending items, updating
each :class:`UpscaleItem` in place so callers can report progress while it runs.
"""

import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from yamm.apps.upscaler.commands import UpscaleCommand
from yamm.apps.upscaler.runner import (
    UpscaleError,
    UpscaleResult,
    run_upscale,
    run_upscale_async,
)
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.shared.files import is_image, iter_images


class ItemStatus(StrEnum):
    """State of one file in a batch."""

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass(slots=True)
class UpscaleItem:
    """One input file and what happened to it."""

    command: UpscaleCommand
    status: ItemStatus = ItemStatus.PENDING
    error: str | None = None
    seconds: float | None = None

    @property
    def input_path(self) -> Path:
        """Return the source image."""
        return self.command.input_path

    @property
    def output_path(self) -> Path:
        """Return the upscaled image."""
        return self.command.output_path


@dataclass(slots=True)
class UpscaleBatch:
    """All items of one upscaling run."""

    items: list[UpscaleItem] = field(default_factory=list)

    def count(self, status: ItemStatus) -> int:
        """Return the number of items in ``status``."""
        return sum(item.status is status for item in self.items)

    @property
    def finished(self) -> int:
        """Return the number of items that are no longer pending or running."""
        return sum(
            item.status in {ItemStatus.DONE, ItemStatus.SKIPPED, ItemStatus.FAILED}
            for item in self.items
        )

    @property
    def current(self) -> UpscaleItem | None:
        """Return the item being upscaled right now."""
        return next((i for i in self.items if i.status is ItemStatus.RUNNING), None)


def collect_inputs(paths: Iterable[Path], *, recursive: bool = False) -> list[Path]:
    """Expand folders into their images; keep image files; drop duplicates."""
    found: dict[Path, None] = {}
    for path in paths:
        if path.is_dir():
            found.update(dict.fromkeys(sorted(iter_images(path, recursive=recursive))))
        elif is_image(path):
            found[path] = None
    return list(found)


def output_name(input_path: Path, command: UpscaleCommand) -> str:
    """Return ``<stem>_x<scale>.<format>``, e.g. ``beach_x4.png``."""
    return f"{input_path.stem}_x{command.scale}.{command.output_format}"


def plan_batch(
    inputs: Iterable[Path],
    settings: UpscalerSettings,
    *,
    output_dir: Path | None = None,
    overwrite: bool = False,
    **overrides: Any,
) -> UpscaleBatch:
    """Create the items for ``inputs``; existing outputs are skipped unless ``overwrite``.

    Inputs with the same name (from different folders) get numbered outputs
    (``beach_x4.png``, ``beach_x4-2.png``) instead of overwriting each other.
    """
    target_dir = output_dir or settings.output_dir
    template = settings.command(Path(), Path(), **overrides)
    batch = UpscaleBatch()
    taken: set[Path] = set()
    for input_path in inputs:
        name = Path(output_name(input_path, template))
        output, n = target_dir / name, 1
        while output in taken:
            n += 1
            output = target_dir / f"{name.stem}-{n}{name.suffix}"
        taken.add(output)
        item = UpscaleItem(template.with_paths(input_path, output))
        if output.exists() and not overwrite:
            item.status = ItemStatus.SKIPPED
            item.error = "output exists"
        batch.items.append(item)
    return batch


def _record(
    item: UpscaleItem, start: float, result: UpscaleResult | None, error: str | None
) -> None:
    """Store the outcome of one run on ``item``."""
    item.seconds = round(time.perf_counter() - start, 2)
    if result is not None and result.ok:
        item.status = ItemStatus.DONE
        return
    item.status = ItemStatus.FAILED
    if error is None and result is not None:
        error = (result.stderr.strip().splitlines() or [f"exit code {result.returncode}"])[-1]
    item.error = error


def run_batch(
    batch: UpscaleBatch,
    timeout: float | None = None,
    on_item: Callable[[UpscaleItem], None] | None = None,
) -> UpscaleBatch:
    """Upscale all pending items synchronously; ``on_item`` is called after each one."""
    for item in batch.items:
        if item.status is not ItemStatus.PENDING:
            continue
        item.status, start = ItemStatus.RUNNING, time.perf_counter()
        try:
            _record(item, start, run_upscale(item.command, timeout), None)
        except UpscaleError as exc:
            _record(item, start, None, str(exc))
        if on_item is not None:
            on_item(item)
    return batch


type AsyncRunner = Callable[[UpscaleCommand, float | None], Awaitable[UpscaleResult]]


async def run_batch_async(
    batch: UpscaleBatch,
    timeout: float | None = None,
    on_item: Callable[[UpscaleItem], Awaitable[None]] | None = None,
    runner: AsyncRunner = run_upscale_async,
) -> UpscaleBatch:
    """Upscale all pending items without blocking the event loop.

    ``on_item`` is awaited after each item (e.g. to record it in the database);
    ``runner`` executes one command (locally, or e.g. on the upscale agent).
    """
    for item in batch.items:
        if item.status is not ItemStatus.PENDING:
            continue
        item.status, start = ItemStatus.RUNNING, time.perf_counter()
        try:
            _record(item, start, await runner(item.command, timeout), None)
        except UpscaleError as exc:
            _record(item, start, None, str(exc))
        if on_item is not None:
            await on_item(item)
    return batch
