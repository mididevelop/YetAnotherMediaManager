from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from yamm.apps.duplicate_finder.models import EMBEDDING_DIM, ImageEmbedding
from yamm.apps.duplicate_finder.service import (
    Match,
    find_similar,
    group_by_name,
    group_duplicates,
    upsert_embeddings,
)
from yamm.apps.duplicate_finder.variants import VariantRules, drop_variants
from yamm.shared.vector_search import DEFAULT_EF_SEARCH

DIALECT = postgresql.dialect()


class RecordingSession:
    """Minimal stand-in for ``AsyncSession`` that records executed statements."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    async def execute(self, stmt: Any) -> Any:
        self.statements.append(str(stmt.compile(dialect=DIALECT)))
        return self

    def __iter__(self) -> Iterator[tuple[str, float]]:
        return iter([("/img/b.png", 0.05)])


def test_table_ddl() -> None:
    ddl = str(CreateTable(ImageEmbedding.__table__).compile(dialect=DIALECT))
    assert "image_embeddings" in ddl
    assert f"HALFVEC({EMBEDDING_DIM})" in ddl
    assert "UNIQUE (file_path)" in ddl
    (index,) = ImageEmbedding.__table__.indexes
    index_ddl = str(CreateIndex(index).compile(dialect=DIALECT))
    assert "USING hnsw" in index_ddl and "halfvec_cosine_ops" in index_ddl


async def test_upsert_uses_on_conflict() -> None:
    session = RecordingSession()
    n = await upsert_embeddings(session, {Path("/img/a.png"): [0.0] * EMBEDDING_DIM}, "m")  # type: ignore[arg-type]
    assert n == 1
    (sql,) = session.statements
    assert "ON CONFLICT (file_path) DO UPDATE" in sql


async def test_find_similar_orders_by_cosine_distance() -> None:
    session = RecordingSession()
    matches = await find_similar(session, [0.0] * EMBEDDING_DIM, exclude=Path("/img/a.png"))  # type: ignore[arg-type]
    *settings, sql = session.statements
    # deeper than pgvector's default of 40, iterative so a filter cannot thin out the rows
    assert settings[:2] == [
        f"SET LOCAL hnsw.ef_search = {DEFAULT_EF_SEARCH}",
        "SET LOCAL hnsw.iterative_scan = strict_order",
    ]
    assert "<=>" in sql and "ORDER BY" in sql and "LIMIT" in sql
    assert matches[0].file_path == Path("/img/b.png")


def test_scan_folder_finds_resized_copy(tmp_path: Path) -> None:
    pytest.importorskip("imagededup")
    from PIL import Image, ImageDraw

    from yamm.apps.duplicate_finder.features import create_cnn, encode_file
    from yamm.apps.duplicate_finder.service import scan_folder

    img = Image.new("RGB", (320, 240), "white")
    draw = ImageDraw.Draw(img)
    for i in range(8):
        draw.rectangle((i * 40, i * 25, i * 40 + 60, i * 25 + 50), fill=(30 * i, 200 - 20 * i, 90))
    img.save(tmp_path / "a.png")
    img.resize((160, 120)).save(tmp_path / "a_small.jpg")
    Image.new("RGB", (320, 240), "navy").save(tmp_path / "b.png")

    cnn = create_cnn()
    assert len(encode_file(cnn, tmp_path / "a.png")) == EMBEDDING_DIM
    result = scan_folder(cnn, tmp_path)
    assert [m.file_path.name for m in result[tmp_path / "a.png"]] == ["a_small.jpg"]
    assert tmp_path / "b.png" not in result


def test_group_duplicates_merges_transitive_matches() -> None:
    a, b, c, d, e = (Path(f"/{n}.png") for n in "abcde")
    result = {
        a: [Match(b, 0.05)],
        b: [Match(a, 0.05), Match(c, 0.08)],
        c: [Match(b, 0.08)],
        d: [Match(e, 0.01)],
        e: [Match(d, 0.01)],
    }
    assert group_duplicates(result) == [[a, b, c], [d, e]]


def test_group_by_name_ignores_case_and_optionally_the_extension() -> None:
    files = [Path(p) for p in ("/x/a.jpg", "/y/A.JPG", "/y/a.png", "/z/b.jpg")]
    assert group_by_name(files) == [[Path("/x/a.jpg"), Path("/y/A.JPG")]]
    assert group_by_name(files, with_extension=False) == [
        [Path("/x/a.jpg"), Path("/y/A.JPG"), Path("/y/a.png")]
    ]


def test_drop_variants_by_folder_and_group() -> None:
    a, b = Path("/v/x/a.jpg"), Path("/v/y/b.jpg")
    c, d = Path("/v2/c.jpg"), Path("/w/d.jpg")
    result = {
        a: [Match(b, 0.01), Match(c, 0.02)],
        b: [Match(a, 0.01)],
        c: [Match(a, 0.02), Match(d, 0.03)],
        d: [Match(c, 0.03)],
    }
    # nested entries count as the outer one; /v2 is no sub-folder of /v
    rules = VariantRules(dirs=("/v", "/v/x"))
    kept, dropped = drop_variants(result, rules)
    assert dropped == 1
    assert kept == {a: [Match(c, 0.02)], c: [Match(a, 0.02), Match(d, 0.03)], d: [Match(c, 0.03)]}
    assert rules.folder_of(Path("/v2/c.jpg")) is None

    kept, dropped = drop_variants(result, VariantRules(groups={c: 7, d: 7, a: 8}))
    assert dropped == 1
    assert set(kept) == {a, b, c} and kept[c] == [Match(a, 0.02)]
    # no rules: the result as it is
    assert drop_variants(result, VariantRules()) == (result, 0)
