"""Upscale many images one after another (the GPU handles one image at a time).

:func:`plan_batch` decides the output file of every input; :func:`run_batch_async`
(server) and :func:`run_batch` (CLI) then work through the pending items, updating
each :class:`UpscaleItem` in place so callers can report progress while it runs.
"""

import time
from collections.abc import Awaitable, Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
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
from yamm.shared.files import is_upscalable, iter_images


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
    #: the output lies next to the source; its catalog image switches to it when done
    switch_catalog: bool = False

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
            images = iter_images(path, recursive=recursive)
            found.update(dict.fromkeys(sorted(p for p in images if is_upscalable(p))))
        elif is_upscalable(path):
            found[path] = None
    return list(found)


def output_name(input_path: Path, command: UpscaleCommand) -> str:
    """Return ``<stem>_x<scale>.<format>``, e.g. ``beach_x4.png``."""
    return f"{input_path.stem}_x{command.scale}.{command.output_format}"


#: source suffixes Upscayl can write again; other sources become PNG
SOURCE_FORMATS = {".jpg": "jpg", ".jpeg": "jpg", ".png": "png", ".webp": "webp"}


def beside_source(input_path: Path, command: UpscaleCommand) -> UpscaleCommand:
    """Target ``<stem>_x<scale><suffix>`` next to the source, in the source's format.

    E.g. ``/pics/beach.jpeg`` at 2x becomes ``/pics/beach_x2.jpeg`` (JPEG); a TIFF
    becomes ``beach_x2.png``.
    """
    fmt = SOURCE_FORMATS.get(input_path.suffix.lower())
    suffix = input_path.suffix if fmt else ".png"
    output = input_path.with_name(f"{input_path.stem}_x{command.scale}{suffix}")
    return replace(command, input_path=input_path, output_path=output, output_format=fmt or "png")


def plan_batch(
    inputs: Iterable[Path],
    settings: UpscalerSettings,
    *,
    output_dir: Path | None = None,
    overwrite: bool = False,
    beside: Collection[Path] = (),
    **overrides: Any,
) -> UpscaleBatch:
    """Create the items for ``inputs``; existing outputs are skipped unless ``overwrite``.

    Inputs with the same name (from different folders) get numbered outputs
    (``beach_x4.png``, ``beach_x4-2.png``) instead of overwriting each other. Inputs in
    ``beside`` (catalog images) are written next to their source (:func:`beside_source`)
    and switch their catalog image to the result.
    """
    target_dir = output_dir or settings.output_dir
    template = settings.command(Path(), Path(), **overrides)
    batch = UpscaleBatch()
    taken: set[Path] = set()
    for input_path in inputs:
        if input_path in beside:
            command = beside_source(input_path, template)
            if command.output_path in taken:
                continue  # the same source twice
            taken.add(command.output_path)
            item = UpscaleItem(command, switch_catalog=True)
            if command.output_path.exists() and not overwrite:
                item.status, item.error = ItemStatus.SKIPPED, "output exists"
            batch.items.append(item)
            continue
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
