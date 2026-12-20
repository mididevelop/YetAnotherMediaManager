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
        # shortened hashes leave nothing, the number after a hash goes with it
        ("a604c8129f58d00f401ef073138e880bd19d_0504", [], "", {naming.HASH}),
        ("e5702e60651d9a550b811f7d6df5f7d29d8bb4", [], "", {naming.HASH}),
        ("daf93b459dc384216220074050843b_56882721", [], "", {naming.HASH}),
        ("f4434fd06ee58861d595be5ad180cec9f0882_493", [], "", {naming.HASH}),
        ("alice_3228e2c8d1b7a6f5e4c3b2a1908f7e6d_002", [], "alice", {naming.HASH}),
        ("alice_3228e2c8d1b7a6f5e4c3b2a1908f7e6d_bath", [], "alice_bath", {naming.HASH}),
        # long numbers are no hash (no letter a–f): a timestamp stays
        ("scan_20230101123456", [], "scan_20230101123456", set()),
        # UUIDs go with the DeviantArt id before them, also cut off
        (
            "dach9zl-e88b7411-4d82-4cdd-8177-7d69752b1b9d-pigmillion",
            [],
            "pigmillion",
            {naming.FORM, naming.HASH},
        ),
        (
            "sarah rapetacular 46ea1bc5-610b-4a54-874a-78fc6e8d03",
            [],
            "sarah_rapetacular",
            {naming.FORM, naming.HASH},
        ),
        (
            "defeated_by_goblins_dcwyyun-28adf048-1d73-46",
            [],
            "defeated_by_goblins",
            {naming.FORM, naming.HASH},
        ),
        ("dd5wle1_d400a020_02e7_40fa", [], "", {naming.HASH}),
        ("dragons_20230101_2024", [], "dragons_20230101_2024", set()),
        # a name of nothing but a short hash and numbers is left empty
        ("bf7e433_6", [], "", {naming.HASH}),
        ("de19e72_3-001", [], "", {naming.FORM, naming.HASH}),
        # a six-digit hex code at the end of real words goes, "hq" is a filler
        ("zoey_96a4a0", [], "zoey", {naming.HASH}),
        (
            "2017-0113AnuFelPornoCam08a-HQ-1FC3DD",
            [],
            "2017_0113anufelpornocam08a",
            {naming.FORM, naming.HASH, naming.FILLER},
        ),
        # longer codes at the end stay: they may be ids (a map and its frame)
        ("ep2_outland_11b0021", [], "ep2_outland_11b0021", set()),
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


KMS = [["1kmspaint"]]


@pytest.mark.parametrize(
    ("old", "new", "reasons"),
    [
        (
            "kmspaint bioshock bioshock_infinite elizabeth -55595-1",
            "bioshock_elizabeth",
            {naming.ARTIST, naming.FORM, naming.PART, naming.POST_ID},
        ),
        (
            "1kmspaint_bioshock_bioshock_infinite_burial_at_sea_elizabeth_so_6065",
            "bioshock_infinite_burial_at_sea_elizabeth",
            {naming.ARTIST, naming.FILLER, naming.PART, naming.POST_ID},
        ),
        ("bayonetta bayonetta_(game) bayonetta_2", "bayonetta", {naming.FORM, naming.PART}),
        ("star_wars star_wars rey", "star_wars_rey", {naming.FORM, naming.PART}),
        ("Deep deep", "deep_deep", {naming.FORM}),
        (
            "combine half-life half-life_2 citizen",
            "combine_half_life_citizen",
            {naming.FORM, naming.PART},
        ),
        ("2023-08-20 20-12-57", "2023_08_20_20_12_57", {naming.FORM}),
        ("gargoyles_2014", "gargoyles_2014", set()),
        ("yennefer_0001", "yennefer", {naming.POST_ID}),
        ("cam_1", "cam_1", set()),
    ],
)
def test_series_parts_post_ids_and_misspelt_artists(old: str, new: str, reasons: set[str]) -> None:
    """Parts going on from an earlier one, ids with a counter, an artist one letter off."""
    cleaned = clean(old, artists=KMS)
    assert cleaned.stem == new
    assert cleaned.reasons == reasons


def test_misspelt_artists_need_a_long_name() -> None:
    """Short names are not matched loosely (``aki`` is no ``akr``)."""
    assert clean("akr_lulu", artists=[["aki"]]).stem == "akr_lulu"
    assert clean("deadboltreturns_raven", artists=[["deadboldreturns"]]).stem == "raven"


def test_switches_keep_post_ids_and_hashes() -> None:
    """Both can be kept (§ 3.2)."""
    old = "ellie_ab4128edfcbe39f6ba1c8944e25ef652_276295"
    assert clean(old, drop_post_ids=False, drop_hashes=False).stem == old


def test_long_names_are_cut_at_a_word() -> None:
    """At most 80 characters, cut between words (§ 3.6)."""
    cleaned = clean("_".join(f"word{chr(97 + i % 26)}" for i in range(30)))
    assert len(cleaned.stem) <= naming.MAX_STEM
    assert cleaned.stem.split("_")[-1].startswith("word")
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


def test_numbers_only_name_nothing_but_dates_do() -> None:
    """Pages, ids and numbers left of another script take the folder's name (§ 3.4)."""
    for stem in ("001", "1_10", "1190283447", "2016"):
        assert naming.numbers_only(stem), stem
        assert naming.settled(stem, ["jpg"]) is None, stem
    for stem in ("2022_03_14", "2023_08_25_20_39_10", "20200327_2020", "p12", "cam_3", ""):
        assert not naming.numbers_only(stem), stem
    assert clean("詰め合わせ2016_肉蟲_59363514_05").stem == "2016"
    assert naming.fallback([], "Issue 1 - The Beginning", False) == (
        "issue_1_the_beginning",
        naming.FOLDER,
    )
    assert naming.fallback([], "76679143_1-8", False) == ("bild", naming.FOLDER)
