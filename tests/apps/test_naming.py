"""The rules of one file name scheme (``naming.py``, ``specs/umbenennen.md`` § 3)."""

import pytest

from yamm.apps.thumbnail_viewer import naming
from yamm.apps.thumbnail_viewer.naming import Unit, clean, number

PEST = [["pestilencesfm"]]


@pytest.mark.parametrize(
    ("old", "artists", "new", "reasons"),
    [
        ("Ciri 10", [], "ciri_10", {naming.FORM}),
        ("ellie_the_last_of_us_276295", [], "ellie_the_last_of_us", {naming.POST_ID}),
        (
            "tifa_lockhart_final_fantasy_series_pestilencesfm_466832",
            PEST,
            "tifa_lockhart_final_fantasy_series",
            {naming.POST_ID, naming.ARTIST},
        ),
        ("doa_ab4128edfcbe39f6ba1c8944e25ef652", [], "doa", {naming.HASH}),
        (
            "harley_quinn_yagskie6f42387d982d7a5bcf7f9911ab9d1159",
            [],
            "harley_quinn_yagskie",
            {naming.HASH},
        ),
        (
            "Deadboltreturns Casual Raven 6042a70579238",
            [],
            "deadboltreturns_casual_raven",
            {naming.FORM, naming.HASH},
        ),
        ("475c2ec5ff3ae467a50087b475426388", [], "", {naming.HASH}),
        ("DOA_VP8", [], "doa", {naming.FORM, naming.FILLER}),
        ("final_fantasy_(series) lulu", [], "final_fantasy_series_lulu", {naming.FORM}),
        ("StarWars_2015_001-B_small", [], "starwars_2015_001_b", {naming.FORM, naming.FILLER}),
        ("a (83)", [], "a", {naming.COPY}),
        ("Café Größe", [], "cafe_groe", {naming.FORM}),
        ("p12", [], "p12", set()),
        ("studio_kuma_bath", [["studio", "kuma"]], "bath", {naming.ARTIST}),
        ("studiokuma_bath", [["studio", "kuma"]], "bath", {naming.ARTIST}),
    ],
)
def test_clean(old: str, artists: list[list[str]], new: str, reasons: set[str]) -> None:
    """Each rule of § 3.1–3.3 on names taken from a real catalog."""
    cleaned = clean(old, artists=artists)
    assert cleaned.stem == new
    assert cleaned.reasons == reasons


def test_switches_keep_post_ids_and_hashes() -> None:
    """Both can be kept (§ 3.2)."""
    old = "ellie_ab4128edfcbe39f6ba1c8944e25ef652_276295"
    assert clean(old, drop_post_ids=False, drop_hashes=False).stem == old


def test_long_names_are_cut_at_a_word() -> None:
    """At most 80 characters, cut between words (§ 3.6)."""
    cleaned = clean("_".join(["word"] * 30))
    assert len(cleaned.stem) <= naming.MAX_STEM
    assert cleaned.stem.endswith("word")
    assert naming.CUT in cleaned.reasons


def test_fallback() -> None:
    """Tags first, then the folder without its number, then bild/video (§ 3.4)."""
    assert naming.fallback(["resident", "evil", "jill"], "x", False) == (
        "resident_evil_jill",
        naming.TAGS,
    )
    assert naming.fallback([], "002_pure", False) == ("pure", naming.FOLDER)
    assert naming.fallback([], "123", True) == ("video", naming.FOLDER)


def test_extension() -> None:
    """Lower case, jpeg → jpg (§ 3.1)."""
    assert naming.extension("JPEG") == "jpg"
    assert naming.extension("PNG") == "png"
    assert naming.extension("webm") == "webm"


def test_settled_names_are_recognised() -> None:
    """A name in the scheme, with or without a counter, stays (§ 3.7)."""
    assert naming.settled("lara_croft-002", ["jpg"]) == ("lara_croft", 2)
    assert naming.settled("lara_croft", ["jpg"]) == ("lara_croft", None)
    assert naming.settled("lara_croft", ["JPG"]) is None
    assert naming.settled("Lara_croft", ["jpg"]) is None
    assert naming.settled("doa_vp8", ["webm"]) is None


def _unit(old: str, stem: str = "", **kw: object) -> Unit:
    return Unit(old=old, stem=stem, order=naming.natural_key(old), **kw)  # pyright: ignore[reportArgumentType]


def test_numbering_follows_the_old_order() -> None:
    """Equal names count on with -001 in natural order of the old names (§ 3.5)."""
    units = [_unit("a (10)", "a"), _unit("a (2)", "a"), _unit("b", "b")]
    assert number(units, []) == []
    assert [u.final for u in units] == ["a-002", "a-001", "b"]
    assert [u.numbered for u in units] == [True, True, False]


def test_numbering_skips_taken_names_and_ignores_case() -> None:
    """A file that stays blocks its name, whatever its case (NTFS)."""
    units = [_unit("x1", "a"), _unit("x2", "a")]
    number(units, ["A-001"])
    assert [u.final for u in units] == ["a-002", "a-003"]
    single = [_unit("x", "a")]
    number(single, ["a"])
    assert single[0].final == "a-001"


def test_numbering_is_stable() -> None:
    """Counters given before stay; new files count on after the highest (§ 3.7)."""
    units = [
        _unit("a-001", settled=("a", 1)),
        _unit("a-003", settled=("a", 3)),
        _unit("new", "a"),
    ]
    number(units, [])
    assert [u.final for u in units] == ["a-001", "a-003", "a-004"]
    again = [_unit("a-001", settled=("a", 1))]
    number(again, [])
    assert again[0].final == "a-001"


def test_a_settled_single_name_is_numbered_when_another_joins() -> None:
    """foo.jpg becomes foo-001 when a second foo comes (§ 3.7)."""
    units = [_unit("foo", settled=("foo", None)), _unit("foo_123456", "foo")]
    number(units, [])
    assert [u.final for u in units] == ["foo-001", "foo-002"]


def test_wider_counters_for_large_groups() -> None:
    """Three digits, more from 1000 on."""
    units = [_unit(f"x{i}", "a") for i in range(1000)]
    number(units, [])
    assert units[0].final == "a-0001"


def test_names_given_by_hand() -> None:
    """A name given by hand is taken; a taken one is a problem."""
    units = [_unit("x", "a", fixed="Mein Name"), _unit("y", "b", fixed="keep")]
    assert number(units, ["keep"]) == ["y"]
    assert units[0].final == "Mein Name"


def test_sidecar_names() -> None:
    """``image.ext.xmp`` follows the image, ``stem.json`` the stem."""
    args = ("A.JPG", "a.jpg", "A", "a")
    assert naming.sidecar_name("A.JPG.xmp", *args) == "a.jpg.xmp"
    assert naming.sidecar_name("A.json", *args) == "a.json"
    assert naming.sidecar_name("A.info.json", *args) == "a.info.json"
