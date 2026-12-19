"""Convert the prompt of a catalog image for other generators and store it as a proposal.

One run handles one image and the targets asked for (SDXL, Midjourney, Flux). The
proposals are saved beside the image (``prompt_suggestions``, one per image and target;
a new run replaces the old one); the sidecar and the original prompt stay as they are.
The model is only loaded when a target needs it (a keyword prompt for SDXL does not).
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.captioner.model import Captioner
from yamm.apps.prompt_manager.convert import (
    Conversion,
    SourcePrompt,
    Target,
    TokenCounter,
    convert_prompt,
    estimate_tokens,
    needs_model,
)
from yamm.apps.prompt_manager.models import Prompt, PromptImage, PromptSuggestion
from yamm.shared.jobs import CancelToken

type RewriterLoader = Callable[[], Awaitable[Captioner]]


class NoPromptError(LookupError):
    """The image does not exist or has no linked prompt."""


@dataclass(slots=True)
class ConversionProgress:
    """Live state of a conversion run: ``queued``, ``loading``, ``converting``, ``done``."""

    image_id: int
    targets: list[str] = field(default_factory=list)
    phase: str = "queued"
    #: targets converted and saved so far
    saved: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ConversionResult:
    """Outcome of a finished run."""

    image_id: int
    saved: list[str]


def details(conversion: Conversion) -> dict[str, object]:
    """Return what is stored in ``prompt_suggestions.details`` for a conversion."""
    found: dict[str, object] = {"path": "model" if conversion.rewritten else "mechanical"}
    if conversion.style is not None:
        found["style"] = str(conversion.style)
    if conversion.tokens is not None:
        found["tokens"] = conversion.tokens
    if conversion.generator is not None:
        found["generator"] = {
            key: value for key, value in asdict(conversion.generator).items() if value is not None
        }
    return found


async def _source(session: AsyncSession, image_id: int) -> tuple[Prompt, SourcePrompt]:
    prompt = await session.scalar(
        select(Prompt)
        .join(PromptImage, PromptImage.prompt_id == Prompt.id)
        .where(PromptImage.image_id == image_id)
    )
    if prompt is None:
        raise NoPromptError(f"image {image_id} has no prompt")
    return prompt, SourcePrompt(
        text=prompt.effective,
        negative=prompt.negative,
        width=prompt.width,
        height=prompt.height,
        sampler=prompt.sampler,
        steps=prompt.steps,
        cfg_scale=prompt.cfg_scale,
        seed=prompt.seed,
        model=prompt.model,
    )


async def convert_image(
    session_factory: async_sessionmaker[AsyncSession],
    load_rewriter: RewriterLoader,
    targets: Sequence[Target],
    progress: ConversionProgress,
    cancel: CancelToken | None = None,
    count_tokens: TokenCounter = estimate_tokens,
) -> ConversionResult:
    """Convert the prompt of ``progress.image_id`` for ``targets`` and save each result.

    Raises :class:`NoPromptError` before the model is loaded if there is nothing to convert;
    a target that fails keeps the proposals saved before it.
    """
    async with session_factory() as session:
        prompt, source = await _source(session, progress.image_id)
        rewriter: Captioner | None = None
        if any(needs_model(source, target) for target in targets):
            progress.phase = "loading"
            rewriter = await load_rewriter()
        progress.phase = "converting"
        for target in targets:
            if cancel is not None:
                cancel.check()
            conversion = await asyncio.to_thread(
                convert_prompt, source, target, rewriter, count_tokens
            )
            values = {
                "image_id": progress.image_id,
                "prompt_id": prompt.id,
                "target": str(target),
                "text": conversion.text,
                "negative": conversion.negative,
                "notes": conversion.notes,
                "model": rewriter.model_name if conversion.rewritten and rewriter else None,
                "details": details(conversion),
            }
            statement = insert(PromptSuggestion).values(**values)
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=["image_id", "target"],
                    set_={k: v for k, v in values.items() if k not in ("image_id", "target")}
                    | {"created_at": statement.excluded.created_at},
                )
            )
            await session.commit()
            progress.saved.append(str(target))
    progress.phase = "done"
    return ConversionResult(progress.image_id, list(progress.saved))
