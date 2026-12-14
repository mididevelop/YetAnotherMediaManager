"""Names in file and folder names and the tags they give (``/api/names``, ``specs/namen.md``).

The list of names is proposed by a job (``POST /api/names/scan``, also after every
import once the list is in use). Changes of names are answered at once; the next scan
counts the names again and gives the images their tags, so the UI queues one behind them.
"""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.name_tagger import names as lib
from yamm.apps.name_tagger.matching import NameKind, Rule
from yamm.apps.name_tagger.models import CatalogName
from yamm.apps.thumbnail_viewer.deps import SessionDep, StateDep, require_feature
from yamm.apps.thumbnail_viewer.manage_api import job_out, queue_names
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.schemas import JobOut
from yamm.shared.catalog_profile import Feature

router = APIRouter(
    prefix="/api/names",
    tags=["names"],
    dependencies=[Depends(require_feature(Feature.NAME_TAGS))],
)

#: folders shown as examples of what lies below a rule's folder
RULE_EXAMPLES = 4


class RuleIn(BaseModel):
    """What the folders below a folder are named after, level by level (blank: nothing)."""

    dir: str = Field(max_length=4096)
    levels: list[Literal["", "artist", "series", "character"]] = Field(max_length=6)


class RuleOut(RuleIn):
    """A rule and folders it applies to (relative to its folder)."""

    examples: list[str]


class NameOut(BaseModel):
    """A name of the list."""

    id: int
    kind: NameKind
    label: str
    spellings: list[str]
    series_id: int | None
    state: Literal["proposed", "approved", "ignored"]
    anywhere: bool
    #: the tag it gives or would get
    tag: str
    #: that tag exists
    tag_exists: bool
    #: the tag is an existing one with a similar name: to be checked
    similar: bool
    #: top-level tag an approval merges into ``tag``
    takes_over: str | None
    images: int
    elsewhere: int
    unsure: int


class NamesOut(BaseModel):
    """The rules and the names of the catalog."""

    rules: list[RuleOut]
    #: rules for folders that look like artists or series and have no rule yet
    suggested_rules: list[RuleOut]
    names: list[NameOut]


class RulesIn(BaseModel):
    """The new rules (all of them)."""

    rules: list[RuleIn] = Field(max_length=50)


class IdsIn(BaseModel):
    """The names to change."""

    ids: list[int] = Field(min_length=1, max_length=10_000)


class NameIn(BaseModel):
    """A name added by hand."""

    kind: NameKind
    label: str = Field(min_length=1, max_length=100)
    series_id: int | None = None
    state: Literal["proposed", "ignored"] = "proposed"


class NamePatch(BaseModel):
    """New values of a name; omitted ones stay."""

    kind: NameKind | None = None
    label: str | None = Field(default=None, min_length=1, max_length=100)
    spellings: list[str] | None = Field(default=None, max_length=100)
    series_id: int | None = None
    #: blank: the usual tag of the name
    tag: str | None = Field(default=None, max_length=500)
    anywhere: bool | None = None


class MergeIn(BaseModel):
    """The name that stays."""

    into: int


class NameExampleOut(BaseModel):
    """An image with the name in its path and why it counts (or not)."""

    image_id: int
    path: str
    how: Literal["folder", "named", "unsure"]


class StateOut(BaseModel):
    """What taking names out of use did."""

    #: assignments removed from images
    removed: int


class ForgetOut(BaseModel):
    """How many names were dropped."""

    forgotten: int


@contextmanager
def _errors() -> Generator[None]:
    try:
        yield
    except lib.NameNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except lib.NamesError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


async def _out(session: AsyncSession) -> NamesOut:
    names = await lib.all_names(session)
    tags = await lib.tag_paths(session)
    existing = {path.casefold() for path in tags.values()}
    rules = await lib.load_rules(session)
    suggested = await lib.suggested_rules(session)
    folders = (
        list(
            await session.scalars(
                select(CatalogImage.folder).distinct().order_by(CatalogImage.folder)
            )
        )
        if rules or suggested
        else []
    )

    def rule_out(rule: Rule) -> RuleOut:
        below = [f[len(rule.dir) + 1 :] for f in folders if f.startswith(f"{rule.dir}/")]
        deep = [f for f in below if f.count("/") + 1 >= len(rule.levels)] or below
        step = max(1, len(deep) // RULE_EXAMPLES)
        return RuleOut(
            dir=rule.dir,
            levels=[k.value if k else "" for k in rule.levels],  # pyright: ignore[reportArgumentType]
            examples=deep[::step][:RULE_EXAMPLES],
        )

    def name_out(name: CatalogName) -> NameOut:
        path = lib.path_of(name, names, tags)
        over = lib.taken_over(name, tags)
        return NameOut(
            id=name.id,
            kind=NameKind(name.kind),
            label=name.label,
            spellings=name.spellings,
            series_id=name.series_id,
            state=name.state,  # pyright: ignore[reportArgumentType]
            anywhere=name.anywhere,
            tag=path,
            tag_exists=path.casefold() in existing,
            similar=name.similar,
            takes_over=tags[over] if over is not None else None,
            images=name.images,
            elsewhere=name.elsewhere,
            unsure=name.unsure,
        )

    return NamesOut(
        rules=[rule_out(r) for r in rules],
        suggested_rules=[rule_out(r) for r in suggested],
        names=[name_out(n) for n in names.values()],
    )


@router.get("")
async def list_names(session: SessionDep) -> NamesOut:
    """Return the folder rules and all names."""
    return await _out(session)


@router.put("/rules")
async def put_rules(body: RulesIn, session: SessionDep) -> NamesOut:
    """Replace the folder rules (the next scan uses them)."""
    with _errors():
        await lib.set_rules(session, [lib.check_rule(r.dir, r.levels) for r in body.rules])
    return await _out(session)


@router.post("/scan", status_code=status.HTTP_202_ACCEPTED)
async def scan(state: StateDep) -> JobOut:
    """Look for new names, count all and give the tags of the approved ones (a job)."""
    return job_out(queue_names(state))


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_name(body: NameIn, session: SessionDep) -> NamesOut:
    """Add a name by hand (an ignored one keeps shorter names from matching inside it)."""
    with _errors():
        await lib.add(session, body.kind, body.label, body.series_id, body.state)
    return await _out(session)


@router.post("/approve")
async def approve_names(body: IdsIn, session: SessionDep) -> NamesOut:
    """Approve names and create their tags; the next scan gives them to the images."""
    with _errors():
        await lib.approve(session, body.ids)
    return await _out(session)


@router.post("/ignore")
async def ignore_names(body: IdsIn, session: SessionDep) -> StateOut:
    """Ignore names for good; what they gave is taken back."""
    with _errors():
        return StateOut(removed=await lib.set_aside(session, body.ids, lib.IGNORED))


@router.post("/reset")
async def reset_names(body: IdsIn, session: SessionDep) -> StateOut:
    """Propose names again; what they gave is taken back."""
    with _errors():
        return StateOut(removed=await lib.set_aside(session, body.ids, lib.PROPOSED))


@router.post("/forget")
async def forget_names(body: IdsIn, session: SessionDep) -> ForgetOut:
    """Drop proposed and ignored names; the next scan proposes those it still finds."""
    with _errors():
        return ForgetOut(forgotten=await lib.forget(session, body.ids))


@router.patch("/{name_id}")
async def change_name(name_id: int, body: NamePatch, session: SessionDep) -> NamesOut:
    """Change a name; an approved one gives its tags anew with the next scan."""
    new = lib.NameChange(
        kind=body.kind,
        label=body.label,
        spellings=tuple(body.spellings) if body.spellings is not None else None,
        series_id=body.series_id,
        tag_path=body.tag,
        anywhere=body.anywhere,
    )
    with _errors():
        await lib.change(session, name_id, new)
    return await _out(session)


@router.post("/{name_id}/merge")
async def merge_names(name_id: int, body: MergeIn, session: SessionDep) -> NamesOut:
    """Make a name another spelling of the name ``into``."""
    with _errors():
        await lib.merge(session, name_id, body.into)
    return await _out(session)


@router.get("/{name_id}/examples")
async def name_examples(name_id: int, session: SessionDep) -> list[NameExampleOut]:
    """Return images with the name in their path, those it does not count for first."""
    with _errors():
        found = await lib.examples(session, name_id)
    return [
        NameExampleOut(image_id=e.image_id, path=e.path, how=e.how)  # pyright: ignore[reportArgumentType]
        for e in found
    ]
