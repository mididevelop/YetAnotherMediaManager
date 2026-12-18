"""Prompt coverage without a database: cutting prompts into pieces, the verdicts."""

import pytest

from yamm.apps.prompt_manager.coverage import (
    Piece,
    PieceKind,
    coverage_pieces,
    coverage_text,
    judged_phrases,
)
from yamm.apps.semantic_search.coverage import WEAKER_Z, Verdict, judge, peer_score


def _phrases(text: str) -> list[tuple[str, PieceKind, int | None]]:
    return [(p.phrase, p.kind, p.group) for p in coverage_pieces(text)]


def test_pieces_point_into_the_text() -> None:
    text = "A Red Fox, (snowy forest:1.3), [blue sky]"
    pieces = coverage_pieces(text)
    assert [p.phrase for p in pieces] == ["a red fox", "snowy forest", "blue sky"]
    assert [text[p.start : p.end] for p in pieces] == ["A Red Fox", "snowy forest", "blue sky"]


def test_variant_groups_give_one_piece_per_alternative() -> None:
    text = "woman leaning against {a vintage bicycle| a wrought-iron gate }, {cat|8|bird}"
    assert _phrases(text) == [
        ("woman leaning against", PieceKind.PHRASE, None),
        ("a vintage bicycle", PieceKind.VARIANT, 0),
        ("a wrought-iron gate", PieceKind.VARIANT, 0),
        ("cat", PieceKind.VARIANT, 1),
        ("bird", PieceKind.VARIANT, 1),
    ]
    gate = coverage_pieces(text)[2]
    assert text[gate.start : gate.end] == "a wrought-iron gate"


def test_technical_words_and_syntax_are_left_out() -> None:
    text = (
        "masterpiece, best quality :: portrait of a sailor <lora:style_v2:0.8> BREAK"
        " Shot on Canon with 85mm f/1.2. stormy harbour --ar 2:3 --v 6"
    )
    assert _phrases(text) == [
        ("masterpiece", PieceKind.TECHNICAL, None),
        ("best quality", PieceKind.TECHNICAL, None),
        ("portrait of a sailor", PieceKind.PHRASE, None),
        ("shot on canon with 85mm f/1.2", PieceKind.TECHNICAL, None),
        ("stormy harbour", PieceKind.PHRASE, None),
    ]
    assert judged_phrases(text) == {"portrait of a sailor", "stormy harbour"}


def test_long_parts_are_cut_before_motif_words() -> None:
    text = "slipping off one shoulder to reveal freckles with lifelike skin texture"
    assert [p.phrase for p in coverage_pieces(text)] == [
        "slipping off one shoulder",
        "to reveal freckles",
        "with lifelike skin texture",
    ]
    # no motif word: cut into even parts of at most six words
    long = "one two three four five six seven eight nine ten eleven twelve thirteen"
    assert [len(p.phrase.split()) for p in coverage_pieces(long)] == [5, 5, 3]


def test_pieces_without_a_word_are_dropped() -> None:
    assert _phrases("8k, 2, :), a b c") == [("8k", PieceKind.TECHNICAL, None)]
    assert coverage_text("", "full text") == "full text"
    assert coverage_text("main", "full text") == "main"


def _piece(kind: PieceKind, group: int | None = None) -> Piece:
    return Piece("x", 0, 1, kind, group)


def test_verdicts() -> None:
    pieces = [
        _piece(PieceKind.PHRASE),
        _piece(PieceKind.PHRASE),
        _piece(PieceKind.PHRASE),
        _piece(PieceKind.TECHNICAL),
        _piece(PieceKind.VARIANT, 0),
        _piece(PieceKind.VARIANT, 0),
        _piece(PieceKind.VARIANT, 1),
        _piece(PieceKind.VARIANT, 1),
    ]
    z = [2.5, -0.5, 0.3, None, 3.0, 1.5, 1.2, 0.6]
    peer_z = [-3.0, -2.5, -1.0, None, None, None, None, None]
    verdicts = [s.verdict for s in judge(pieces, z, peer_z)]
    assert verdicts == [
        Verdict.CLEAR,  # clearly seen beats weaker than the peers
        Verdict.WEAKER,
        Verdict.NEUTRAL,
        Verdict.TECHNICAL,
        Verdict.CHOSEN,
        Verdict.NOT_CHOSEN,
        Verdict.UNCLEAR,  # leads by less than the margin
        Verdict.UNCLEAR,
    ]
    unscored = judge(pieces, [None] * 8, [None] * 8)
    assert {s.verdict for s in unscored} == {Verdict.NEUTRAL, Verdict.TECHNICAL}


def test_peer_score_has_a_least_spread() -> None:
    # alike peers: the tiny spread is raised, a small difference stays small
    assert peer_score([0.4, 0.6, 0.6, 0.6, 0.6]) == pytest.approx(-0.4)
    assert peer_score([-2.0, 1.0, 1.2, 0.8, 1.1]) < -WEAKER_Z
    assert peer_score([3.0, 0.0, 2.0, 4.0, 6.0]) == pytest.approx(0.0)
