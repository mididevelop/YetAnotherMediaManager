"""Finding names in paths (no database needed)."""

import pytest

from yamm.apps.name_tagger.matching import (
    KNOWN,
    Matcher,
    Name,
    NameKind,
    Rule,
    closest_tag,
    counts_anywhere,
    discover,
    key_of,
    other_spellings,
    word_counts,
)
from yamm.apps.name_tagger.names import NamesError, check_rule, series_rules

RULES = [
    Rule("/m/artists", (NameKind.ARTIST,)),
    Rule("/m/anime", (None, NameKind.SERIES, NameKind.CHARACTER)),
]
NAMES = [
    Name(1, NameKind.ARTIST, ("rrostek", "rrosteksfm"), anywhere=True),
    Name(2, NameKind.ARTIST, ("aki",)),
    Name(3, NameKind.SERIES, ("borderlands",), anywhere=True),
    Name(4, NameKind.CHARACTER, ("maya",), series_id=3),
    Name(5, NameKind.SERIES, ("life is strange",), anywhere=True),
    Name(6, NameKind.CHARACTER, ("rachel",), series_id=5),
    Name(7, NameKind.CHARACTER, ("rachel amber",), series_id=5, anywhere=True),
    Name(8, NameKind.SERIES, ("frozen",)),
]


@pytest.fixture
def matcher() -> Matcher:
    return Matcher(NAMES, RULES)


def test_words_are_cut_at_every_separator() -> None:
    assert key_of("Lara_Croft-2 (x23)") == ("lara", "croft", "2", "x23")
    assert key_of("half-life") == key_of("Half Life") == key_of("half_life")
    assert key_of("__--") == ()


def test_folders_name_artist_series_and_character(matcher: Matcher) -> None:
    assert matcher.match("/m/artists/aki/set 1/x.jpg").folder == {2}
    found = matcher.match("/m/anime/A-E/borderlands/Maya/x.jpg")
    assert found.folder == {3, 4}
    # a character's folder only means the character of that series
    assert matcher.match("/m/anime/A-E/frozen/maya/x.jpg").folder == {8}


def test_whole_words_only_and_other_spellings(matcher: Matcher) -> None:
    assert matcher.match("/m/x/ada rrosteksfm-12.png").named == {1}
    assert matcher.match("/m/x/rrostekky_borderlandsish.png").sure == set()


def test_a_number_or_hash_glued_to_a_name_is_cut_off() -> None:
    matcher = Matcher(
        [
            Name(1, NameKind.ARTIST, ("yagskie",), anywhere=True),
            Name(2, NameKind.CHARACTER, ("rachel amber",), anywhere=True),
            Name(3, NameKind.ARTIST, ("blood", "blood8407"), anywhere=True),
            Name(4, NameKind.OTHER, ("2015",), anywhere=True),
            Name(5, NameKind.OTHER, ("blood8407x",), anywhere=True),
        ],
        [],
    )
    glued = "/m/a/_vidz/harley_quinn_yagskie6f42387d982d7a5bcf7f9911ab9d1159.gif"
    assert matcher.match(glued).named == {1}
    assert matcher.match("/m/x/rachel_amber457408.png").named == {2}
    assert matcher.match("/m/x/blood8407x.png").named == {5}  # a name itself
    # neither other letters nor something glued to a number
    assert not matcher.match("/m/x/yagskies yagskieface 2015pack 20151234.png").sure


def test_ignored_names_do_not_make_others_unclear() -> None:
    def named(**other: bool) -> frozenset[int]:
        approved = Name(1, NameKind.CHARACTER, ("harley quinn",), anywhere=True, approved=True)
        twin = Name(2, NameKind.SERIES, ("harley quinn",), **other)
        return Matcher([approved, twin], []).match("/m/x/harley_quinn.gif").named

    assert named(ignored=True) == named() == {1}
    assert named(approved=True) == frozenset()


def test_series_folders_are_recognised() -> None:
    series = ["borderlands", "frozen", "last of us", "alien", "bioshock"]
    folders = [f"/m/anime/{s[0]}/{s}/maya" for s in series]
    folders += [f"/m/artists/aki/{s}" for s in series] + ["/m/new/frozen"]
    expected = Rule("/m/anime", (None, NameKind.SERIES, NameKind.CHARACTER))
    assert series_rules(folders, series, ["maya"], ["/m/artists"]) == [expected]
    assert series_rules(folders, series, ["maya"], ["/m/artists", "/m/anime"]) == []
    assert series_rules(folders, series[:4], ["maya"], ["/m/artists"]) == []


def test_a_level_of_known_series_and_characters() -> None:
    names = [
        *NAMES,
        Name(9, NameKind.SERIES, ("final fantasy",), approved=True),
        Name(10, NameKind.CHARACTER, ("tifa lockhart",), series_id=9, approved=True),
        Name(11, NameKind.CHARACTER, ("kasumi",), series_id=3),
        Name(12, NameKind.CHARACTER, ("kasumi",), series_id=8),
        Name(13, NameKind.SERIES, ("tifa",), ignored=True),
    ]
    rules = [Rule("/m/artists", (NameKind.ARTIST, KNOWN, KNOWN))]
    matcher = Matcher(names, rules)
    assert matcher.match("/m/artists/aki/tifa/x.jpg").folder == {2, 10}
    assert matcher.match("/m/artists/aki/borderlands/maya/x.jpg").folder == {2, 3, 4}
    assert matcher.match("/m/artists/aki/borderlands/kasumi/x.jpg").folder == {2, 3, 11}
    # two characters of that name: only the series tells which one
    assert matcher.match("/m/artists/aki/kasumi/x.jpg").folder == {2}
    # a level of known names proposes none
    assert discover(["/m/artists/aki/new one/x.jpg"] * 20, rules)[1:] == []


def test_single_words_need_their_series(matcher: Matcher) -> None:
    assert matcher.match("/m/x/autodesk_maya d.va.webm").unsure == {4}
    assert matcher.match("/m/x/borderlands_2-maya.webm").named == {3, 4}
    assert matcher.match("/m/x/date_aki_0.jpg").unsure == {2}
    # the series may stand in a folder, and count only as a hint itself
    assert matcher.match("/m/x/frozen/elsa.jpg").unsure == {8}


def test_the_longest_name_wins(matcher: Matcher) -> None:
    found = matcher.match("/m/x/life_is_strange rachel_amber.jpg")
    assert found.named == {5, 7}
    assert not found.unsure


def test_a_word_of_two_names_needs_the_series() -> None:
    twins = Matcher(
        [
            Name(1, NameKind.SERIES, ("detroit",)),
            Name(2, NameKind.SERIES, ("dc comics",)),
            Name(3, NameKind.CHARACTER, ("kara zor",), series_id=1, anywhere=True),
            Name(4, NameKind.CHARACTER, ("kara zor",), series_id=2, anywhere=True),
        ],
        [],
    )
    assert twins.match("/m/kara_zor.jpg").unsure == {3, 4}
    found = twins.match("/m/kara_zor dc_comics.jpg")
    assert (found.named, found.unsure) == ({4}, {2, 3})


def test_discover_leaves_out_folders_that_only_sort() -> None:
    paths = [
        "/m/artists/mania3d aka 5949772 aka dogpig/a.jpg",
        "/m/artists/misc/a.jpg",
        "/m/artists/loose.jpg",
        *(f"/m/anime/A-E/borderlands/maya/{n}.jpg" for n in range(10)),
        *(f"/m/anime/A-E/borderlands/lilith/{n}.jpg" for n in range(3)),
        *(f"/m/anime/A-E/borderlands/_vidz/{n}.webm" for n in range(20)),
        *(f"/m/anime/A-E/borderlands/maya_set_77646185/{n}.jpg" for n in range(20)),
    ]
    found = discover(paths, RULES)
    assert [(f.kind, f.label, f.images) for f in found] == [
        ("artist", "mania3d", 1),
        ("series", "borderlands", 53),
        ("character", "maya", 10),
    ]
    assert found[0].spellings == ["5949772", "dogpig"]
    assert found[2].series == ("borderlands",)


def test_other_spellings_come_from_the_file_names() -> None:
    words = word_counts(["/x/a rrosteksfm.png", "/x/studiokuma_1.png", "/x/pestilence.png"])
    assert other_spellings(NameKind.ARTIST, "rrostek", words) == ["rrosteksfm"]
    assert other_spellings(NameKind.ARTIST, "studio kuma", words) == ["studiokuma"]
    assert other_spellings(NameKind.ARTIST, "pestilencesfm", words) == ["pestilence"]
    assert other_spellings(NameKind.SERIES, "rrostek", words) == []


def test_the_closest_tag() -> None:
    tags = {"last of us": "last of us", "horizon zero dawn": "horizon zero dawn"}
    assert closest_tag("The Last_of-Us", tags) == ("last of us", False)
    assert closest_tag("horzion zero dawn", tags) == ("horizon zero dawn", True)
    assert closest_tag("halo", tags) is None


def test_what_counts_anywhere() -> None:
    assert counts_anywhere(NameKind.ARTIST, ["tastytextures"])
    assert not counts_anywhere(NameKind.ARTIST, ["alpha"])
    assert not counts_anywhere(NameKind.CHARACTER, ["elizabeth"])
    assert counts_anywhere(NameKind.CHARACTER, ["lara croft"])


def test_rules_are_checked() -> None:
    assert check_rule("/m/artists/", ["artist", "", ""]).levels == (NameKind.ARTIST,)
    for folder, levels in (
        ("m/artists", ["artist"]),
        ("/", ["artist"]),
        ("/m", ["", ""]),
        ("/m", ["character"]),
        ("/m", ["other"]),
        ("/m", ["painter"]),
    ):
        with pytest.raises(NamesError):
            check_rule(folder, levels)
