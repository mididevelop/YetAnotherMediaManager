"""Converting prompts for other generators: the mechanical parts and cleaning answers."""

from collections.abc import Sequence

import pytest
from PIL.Image import Image

from tests.fakes import FakeCaptioner
from yamm.apps.prompt_manager.convert import (
    SDXL_SAMPLER,
    Candidate,
    ConversionError,
    GeneratorValues,
    MidjourneyParameters,
    SourcePrompt,
    Style,
    Target,
    answer_flaws,
    apply_weights,
    aspect_ratio,
    choose,
    clean_answer,
    content_words,
    convert_prompt,
    countable,
    estimate_tokens,
    example_text,
    fit_length,
    invented_items,
    kept_words,
    keyword_items,
    least_kept,
    needs_model,
    prompt_style,
    protect,
    remove_repeats,
    restore,
    sdxl_generator,
    sdxl_size,
    split_midjourney,
    split_parts,
    strip_syntax,
    tidy_keywords,
    weighted_phrases,
)

#: a prompt in sentences: converting it for SDXL needs the model
SENTENCES = "A woman stands in the rain. She holds a red umbrella. She looks at the sea."


def test_strip_syntax_removes_weights_and_tags() -> None:
    text = (
        "masterpiece, (red hair:1.3), ((smile)), [blur], <lora:detail:0.8>, a \\(test\\) BREAK sky"
    )
    assert strip_syntax(text) == "masterpiece, red hair, smile, blur, a (test) sky"
    assert strip_syntax("((a (b:1.2):1.1))") == "a b"
    assert strip_syntax("<lora:x:1>, , ,") == ""


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((1024, 1024), "1:1"),
        ((1216, 832), "3:2"),  # 1.46 snaps to a common ratio
        ((1344, 768), "16:9"),
        ((832, 1216), "2:3"),
        ((1000, 330), "100:33"),
        ((None, 512), None),
    ],
)
def test_aspect_ratio(size: tuple[int | None, int | None], expected: str | None) -> None:
    assert aspect_ratio(*size) == expected


def test_answers_are_cleaned() -> None:
    assert clean_answer('```\nPrompt: "A red ball"\n```', Target.FLUX) == "A red ball"
    assert clean_answer("a cat --ar 16:9 --v 6 --no dogs", Target.MIDJOURNEY) == "a cat"
    assert clean_answer("a cat --ar 16:9", Target.SDXL) == "a cat --ar 16:9"
    assert len(clean_answer("word " * 1000, Target.SDXL)) <= 2000


def test_midjourney_gets_ratio_and_no() -> None:
    source = SourcePrompt(
        "(a red ball:1.2), <lora:x:1>",
        negative="(blurry:1.4), text",
        width=1216,
        height=832,
        sampler="Euler",
        steps=30,
    )
    result = convert_prompt(source, Target.MIDJOURNEY, FakeCaptioner())
    assert result.text == "A RED BALL --ar 3:2 --no blurry, text"
    assert result.negative is None
    assert result.notes == "Entfällt: Sampler, Steps, LoRA-Tags"


def test_sdxl_keeps_the_negative_prompt_and_flux_drops_it() -> None:
    source = SourcePrompt(SENTENCES, negative="(blurry:1.4)", steps=20)
    sdxl = convert_prompt(source, Target.SDXL, FakeCaptioner())
    listed = "WOMAN STANDS IN THE RAIN, HOLDS A RED UMBRELLA, LOOKS AT THE SEA"
    assert (sdxl.text, sdxl.negative) == (listed, "(blurry:1.4)")
    assert sdxl.notes == "Für SDXL: Steps 20 → 30"
    assert sdxl.rewritten
    flux = convert_prompt(source, Target.FLUX, FakeCaptioner())
    assert flux.negative is None and flux.notes == "Entfällt: Steps, Negativ-Prompt"


def test_empty_prompt_or_answer_is_an_error() -> None:
    with pytest.raises(ConversionError):
        convert_prompt(SourcePrompt("<lora:x:1>"), Target.SDXL, FakeCaptioner())

    class Silent(FakeCaptioner):
        def rewrite(
            self, instruction: str, text: str, image: Image | None = None, sample: bool = False
        ) -> str:
            return "  "

    with pytest.raises(ConversionError):
        convert_prompt(SourcePrompt(SENTENCES), Target.SDXL, Silent())
    with pytest.raises(ConversionError):
        convert_prompt(SourcePrompt("a ball"), Target.FLUX, Silent())
    # a prompt in sentences cannot be converted without the model
    with pytest.raises(ConversionError):
        convert_prompt(SourcePrompt(SENTENCES), Target.SDXL, None)


def test_midjourney_parameters_of_the_original_are_read() -> None:
    text, found = split_midjourney(
        "a cat on a roof --ar 16:9 --no text, watermark --stylize 250 --v 6.1 --seed 42"
    )
    assert text == "a cat on a roof"
    assert found == MidjourneyParameters((16, 9), ("text", "watermark"), 42, ("--stylize", "--v"))
    assert split_midjourney("well-lit -- not a parameter --ar wide") == (
        "well-lit -- not a parameter",
        MidjourneyParameters(dropped=("--ar",)),
    )


def test_midjourney_parameters_become_ratio_negative_and_notes() -> None:
    source = SourcePrompt(f"{SENTENCES} --ar 2:3 --no blur, text --chaos 10", negative="text")
    sdxl = convert_prompt(source, Target.SDXL, FakeCaptioner())
    assert "--" not in sdxl.text
    assert sdxl.negative == "text, blur"
    assert sdxl.notes == "Entfällt: --chaos"
    mj = convert_prompt(source, Target.MIDJOURNEY, FakeCaptioner())
    assert mj.text.endswith("--ar 2:3 --no text, blur")
    # the size of the image wins over --ar
    sized = SourcePrompt(f"{SENTENCES} --ar 2:3", width=1344, height=768)
    assert convert_prompt(sized, Target.MIDJOURNEY, FakeCaptioner()).text.endswith("--ar 16:9")


def test_variant_groups_and_wildcards_survive_the_model() -> None:
    assert protect("a {red|blue} ball, __hair__, {2$$a|b|c}, {plain}") == (
        "a ⟦1⟧ ball, ⟦2⟧, ⟦3⟧, {plain}",
        ["{red|blue}", "__hair__", "{2$$a|b|c}"],
    )
    # a repeated marker is dropped, a lost one appended
    assert restore("X ⟦2⟧, Y ⟦2⟧ ⟦9⟧", ["{a|b}", "__w__"]) == ("X __w__, Y, {a|b}", [1])

    source = SourcePrompt("A woman holds a {red|blue} umbrella. She looks at __place__.")
    seen: list[str] = []

    class Recording(FakeCaptioner):
        def rewrite(
            self, instruction: str, text: str, image: Image | None = None, sample: bool = False
        ) -> str:
            seen.append(instruction)
            return text.upper()

    for target in Target:
        result = convert_prompt(source, target, Recording())
        assert "{red|blue}" in result.text and "__place__" in result.text, target
    assert all("⟦1⟧" in instruction for instruction in seen)

    class Forgetful(FakeCaptioner):
        def rewrite(
            self, instruction: str, text: str, image: Image | None = None, sample: bool = False
        ) -> str:
            return "a woman with an umbrella"

    lost = convert_prompt(source, Target.FLUX, Forgetful())
    assert lost.text == "a woman with an umbrella, {red|blue}, __place__"
    # verbs of a sentence are content words too: the model dropped them
    assert lost.notes == "Variantengruppen angehängt. Fehlt: holds, looks"
    assert (lost.kept, lost.missing, lost.candidates) == (0.5, ("holds", "looks"), 1)


@pytest.mark.parametrize(
    ("text", "model", "expected"),
    [
        ("1girl, red hair, smile, outdoors, (masterpiece:1.2)", None, Style.KEYWORDS),
        ("a red ball", None, Style.KEYWORDS),
        ("<lora:x:1>", None, Style.KEYWORDS),
        (SENTENCES, None, Style.SENTENCES),
        ("a woman standing in the rain holding a red umbrella, sea, sky", None, Style.SENTENCES),
        # 2 of 3 parts short (0.67): near the line the model name decides
        (
            "a woman standing in the rain holding a red umbrella, sea, sky",
            "sdxl_base",
            Style.KEYWORDS,
        ),
        (
            "red hair, smile, a woman standing in the rain with an umbrella",
            "flux1-dev",
            Style.SENTENCES,
        ),
        # parameters and groups do not count as words
        ("red hair, {smiling|laughing}, --stylize 250 --v 6", None, Style.KEYWORDS),
    ],
)
def test_prompt_style(text: str, model: str | None, expected: Style) -> None:
    assert prompt_style(text, model) is expected


def test_keyword_prompts_for_sdxl_need_no_model() -> None:
    source = SourcePrompt(
        "1girl, (red hair:1.3), ((smile)),\n red hair, [a|b], {sunny|rainy} BREAK sky, "
        "<lora:detail:0.8> --no blur",
        negative="(ugly:1.2), text, text",
        model="sdxl",
    )
    assert not needs_model(source, Target.SDXL)
    assert needs_model(source, Target.FLUX)
    result = convert_prompt(source, Target.SDXL, None)
    assert result.text == (
        "1girl, (red hair:1.3), ((smile)), [a|b], {sunny|rainy} BREAK sky, <lora:detail:0.8>"
    )
    assert result.negative == "(ugly:1.2), text, blur"
    assert not result.rewritten
    assert result.notes == (
        "Ohne Modell übernommen (schon Stichworte). LoRAs übernommen – passen sie zum Zielmodell?"
    )


def test_split_and_tidy_respect_brackets() -> None:
    assert split_parts("a, (b, c:1.2), {d, e|f}\n g,, \\(h, i\\)") == [
        "a",
        "(b, c:1.2)",
        "{d, e|f}",
        "g",
        "\\(h",
        "i\\)",
    ]
    assert tidy_keywords("a,  b ,a, (A:1.2), <lora:x:1>, <lora:x:1>") == "a, b, <lora:x:1>"


def test_weights_are_read_like_automatic1111() -> None:
    assert weighted_phrases(
        "masterpiece, (red hair:1.3), ((smile)), [blur], a (b, c:0.8) d, ((e:1.2)), "
        "[a|b], [x:y:0.5], <lora:q:0.7>, \\(literal\\), (⟦1⟧:1.4)"
    ) == [
        ("red hair", 1.3),
        ("smile", 1.21),
        ("blur", 0.91),
        ("b", 0.8),
        ("c", 0.8),
        ("e", 1.32),
    ]
    assert (
        apply_weights("RED HAIR, red hair woman, smiles", [("red hair", 1.3), ("smile", 1.21)])
        == "(RED HAIR:1.3), red hair woman, smiles"
    )


def test_sentences_for_sdxl_keep_weights_and_loras(monkeypatch: pytest.MonkeyPatch) -> None:
    # the answers are judged here, not the rule for short originals
    monkeypatch.setattr("yamm.apps.prompt_manager.convert.SDXL_SHORT_WORDS", 0)
    source = SourcePrompt(
        "A woman with (red hair:1.3) stands in the rain. She holds a [red] umbrella. "
        "<lora:wet:0.6>, <lora:wet:0.6>"
    )

    class Keywords(FakeCaptioner):
        def rewrite(
            self, instruction: str, text: str, image: Image | None = None, sample: bool = False
        ) -> str:
            return "woman, red hair, rain, red umbrella."

    sdxl = convert_prompt(source, Target.SDXL, Keywords())
    assert sdxl.text == "woman, (red hair:1.3), rain, (red:0.91) umbrella, <lora:wet:0.6>"
    assert sdxl.notes == "LoRAs übernommen – passen sie zum Zielmodell? Fehlt: stands, holds"
    flux = convert_prompt(source, Target.FLUX, Keywords())
    assert "(" not in flux.text and "lora" not in flux.text
    assert flux.notes == "Entfällt: LoRA-Tags. Fehlt: stands, holds"


def words(text: str) -> int:
    """A token counter for tests: one token per word or punctuation mark."""
    return len(text.replace(",", " , ").split())


def test_countable_text_and_estimate() -> None:
    assert countable("a {red|dark blue|2$$x|y} ball, {0.7::tiny|big}, __hair/long_color__") == (
        "a dark blue ball, tiny, hair long color"
    )
    assert countable("(red:1.2) BREAK <lora:x:1> sky") == "red sky"
    assert estimate_tokens("1girl, red hair, smile, outdoors") == 9
    assert estimate_tokens("") == 0


def test_long_sdxl_prompts_get_a_break_or_a_note() -> None:
    short = "a, b, c"
    assert fit_length(short, words) == (short, 5, None)
    parts = [f"w{i} x{i}" for i in range(40)]  # 2 words + comma each: 119 tokens
    text, tokens, note = fit_length(", ".join(parts), words)
    assert tokens == 119
    assert text == f"{', '.join(parts[:25])} BREAK {', '.join(parts[25:])}"
    assert note == "119 Token: BREAK nach dem ersten Abschnitt gesetzt"
    # an own BREAK stays alone
    own = ", ".join(parts[:10]) + " BREAK " + ", ".join(parts[10:])
    assert fit_length(own, words) == (own, 118, None)  # BREAK in place of a comma
    # past two chunks only a note
    long = ", ".join(f"w{i} x{i}" for i in range(60))
    assert fit_length(long, words) == (long, 179, "179 Token: über 150 wirkt der Rest kaum")
    # a first part longer than a chunk cannot be broken at a comma
    huge = " ".join(["w"] * 100) + ", end"
    assert fit_length(huge, words)[0] == huge


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((512, 512), (1024, 1024)),
        ((1216, 832), (1216, 832)),
        ((1920, 1080), (1344, 768)),
        ((832, 1216), (832, 1216)),
        ((1000, 330), (1536, 640)),
        ((9, 16), (768, 1344)),
        ((None, 512), None),
    ],
)
def test_sdxl_size(size: tuple[int | None, int | None], expected: tuple[int, int] | None) -> None:
    assert sdxl_size(*size) == expected


def test_sdxl_generator_values() -> None:
    made_for_sdxl = SourcePrompt("x", width=1024, height=1024, cfg_scale=7.0, steps=25)
    assert sdxl_generator(made_for_sdxl, Style.KEYWORDS) == (
        GeneratorValues(1024, 1024, 7.0, 25, SDXL_SAMPLER),
        None,
    )
    flux = SourcePrompt("x", cfg_scale=3.5, steps=20, sampler="euler", seed=1)
    assert sdxl_generator(flux, Style.SENTENCES, (2, 3)) == (
        GeneratorValues(832, 1216, 6.0, 30, SDXL_SAMPLER),
        f"Für SDXL: CFG 3,5 → 6, Steps 20 → 30, Sampler euler → {SDXL_SAMPLER}",
    )
    # a low CFG is no SDXL original even in keywords; nothing given, nothing to name
    assert sdxl_generator(SourcePrompt("x", cfg_scale=2), Style.KEYWORDS)[1] == (
        "Für SDXL: CFG 2 → 6"
    )
    assert sdxl_generator(SourcePrompt("x"), Style.KEYWORDS) == (
        GeneratorValues(None, None, 6.0, 30, SDXL_SAMPLER),
        None,
    )


def test_sdxl_conversion_carries_tokens_and_generator_values() -> None:
    source = SourcePrompt(
        ", ".join(f"w{i} x{i}" for i in range(40)) + " --ar 16:9", cfg_scale=7, steps=28
    )
    result = convert_prompt(source, Target.SDXL, None, words)
    assert (result.style, result.tokens) == (Style.KEYWORDS, 119)
    assert result.generator == GeneratorValues(1344, 768, 7, 28, SDXL_SAMPLER)
    assert " BREAK " in result.text
    assert result.notes == (
        "Ohne Modell übernommen (schon Stichworte). "
        "119 Token: BREAK nach dem ersten Abschnitt gesetzt"
    )
    flux = convert_prompt(SourcePrompt(SENTENCES), Target.FLUX, FakeCaptioner())
    assert (flux.style, flux.tokens, flux.generator) == (Style.SENTENCES, None, None)


def test_content_words_and_what_a_text_keeps() -> None:
    assert content_words(
        "The main subject holds a lantern in the fog, masterpiece, 85mm, with Hasselblad, "
        "lantern, eine Laterne im Nebel"
    ) == ["subject", "holds", "lantern", "laterne", "nebel"]
    # plural, final e and double s by a crude stem
    assert kept_words(
        ["lanterns", "faces", "dress", "glasses"], "lantern, face, dresses, glass"
    ) == (
        1.0,
        [],
    )
    assert kept_words(["red", "lantern"], "a lantern") == (0.5, ["red"])
    assert kept_words([], "anything") == (1.0, [])


def test_choose_keeps_content_first_then_the_image() -> None:
    rich = Candidate("a", 0, 0.9, ["x"])
    good = Candidate("b", 0, 0.85, ["x", "y"])
    poor = Candidate("c", 0, 0.4, ["x", "y", "z"], {"kept": "nur 40 % des Inhalts behalten"})
    seen: list[list[str]] = []

    def rank(texts: Sequence[str]) -> list[float]:
        seen.append(list(texts))
        return [0.1, 0.3]

    assert choose([rich, good, poor], rank) == (good, 0.3)
    assert seen == [["a", "b"]]  # the poor one is not even judged
    assert choose([rich, good, poor], None) == (rich, None)
    assert choose([rich, good], lambda texts: None) == (rich, None)
    # nobody keeps enough: the one keeping most is the only one left
    fair = Candidate("d", 0, 0.45, [], {"kept": "nur 45 % des Inhalts behalten"})
    assert choose([poor, fair], lambda texts: [0.5]) == (fair, 0.5)
    # one without flaws beats those with flaws, even keeping less
    sentences = Candidate("e", 0, 0.95, [], {"sentences": "ganze Sätze statt Stichwörtern"})
    assert choose([sentences, good], None) == (good, None)


def test_candidates_are_drawn_with_the_image() -> None:
    from PIL import Image as PilImage

    calls: list[tuple[str, tuple[int, int] | None, bool]] = []
    answers = iter(["woman, rain", "woman, rain", "woman, umbrella, rain, sea"])

    class Drawing(FakeCaptioner):
        def rewrite(
            self, instruction: str, text: str, image: Image | None = None, sample: bool = False
        ) -> str:
            calls.append((instruction, image.size if image else None, sample))
            return next(answers)

    picture = PilImage.new("RGB", (8, 6))
    result = convert_prompt(
        SourcePrompt("A woman stands in the rain with an umbrella by the sea."),
        Target.SDXL,
        Drawing(),
        words,
        image=picture,
        candidates=3,
        rank=lambda texts: [len(text) / 100 for text in texts],
    )
    assert [(size, sample) for _, size, sample in calls] == [
        ((8, 6), False),
        ((8, 6), True),
        ((8, 6), True),
    ]
    assert all("The image shows the result" in instruction for instruction, _, _ in calls)
    # the repeated answer counts once; both keep half or more, the image decides
    assert (result.candidates, result.kept, result.missing) == (2, 0.75, ("stands",))
    assert result.text == "woman, umbrella, rain, sea"
    assert result.similarity == 0.26
    assert result.notes == "Fehlt: stands"

    # without an image the instruction does not mention one
    calls.clear()
    answers = iter(["A woman stands in the rain and holds an umbrella, looking at the sea."])
    convert_prompt(SourcePrompt(SENTENCES), Target.FLUX, Drawing())
    assert calls[0][1:] == (None, False)
    assert "The image shows" not in calls[0][0]


def test_example_text_takes_short_keyword_prompts_only() -> None:
    assert example_text("blue sky, (clouds:1.2), {calm|stormy} sea --ar 2:3", None, words) == (
        "blue sky, clouds, stormy sea"
    )
    assert example_text(SENTENCES, None, words) is None
    long = ", ".join(f"w{i} x{i}" for i in range(40))
    assert example_text(long, None, words) is None
    assert example_text("<lora:x:1>", None, words) is None


def test_examples_are_shown_for_sdxl_only() -> None:
    seen: list[str] = []

    class Recording(FakeCaptioner):
        def rewrite(
            self, instruction: str, text: str, image: Image | None = None, sample: bool = False
        ) -> str:
            seen.append(instruction)
            return "woman stands, rain, holds red umbrella, looks at sea"

    shown = ["blue sky, clouds", "red car, street"]
    sdxl = convert_prompt(SourcePrompt(SENTENCES), Target.SDXL, Recording(), examples=shown)
    flux = convert_prompt(SourcePrompt(SENTENCES), Target.FLUX, Recording(), examples=shown)
    assert "not the content" in seen[0] and "- blue sky, clouds\n- red car, street" in seen[0]
    assert "blue sky" not in seen[1]
    assert (sdxl.examples, flux.examples) == (2, None)
    # a keyword prompt for SDXL needs no model, so no examples either
    assert convert_prompt(SourcePrompt("a, b"), Target.SDXL, None, examples=shown).examples is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # a passage copied again later
        (
            "red car, blue sky, a woman in a long red dress walks, sunset. "
            "a woman in a long red dress walks, sunset",
            ("red car, blue sky, a woman in a long red dress walks, sunset.", 9),
        ),
        # the same sentence twice, and a stutter
        (
            "a real photo, a candid photo. a real photo, a candid photo. "
            "A photo of A photo of A photo of a cat",
            ("a real photo, a candid photo. A photo of a cat", 12),
        ),
        # the beginning started again at the end, cut off
        (
            "masterpiece, best quality, a cat on a roof, 8k, masterpiece, best quality, a cat on",
            ("masterpiece, best quality, a cat on a roof, 8k", 6),
        ),
        # case, punctuation and line breaks do not matter
        ("A, b c d e f g.\n a B c D e f G", ("A, b c d e f g.", 7)),
        # a copied weight goes, a repeat with another weight is emphasis and stays
        ("x, (a b c d e f:1.3), y, (a b c d e f:1.3), z", ("x, (a b c d e f:1.3), y, z", 6)),
        ("a b c d e f, (a b c d e f:1.2), g", ("a b c d e f, (a b c d e f:1.2), g", 0)),
        # short repeats elsewhere stay; a run cutting a group stays
        (
            "very very red, a red dress, a red dress hem",
            ("very very red, a red dress, a red dress hem", 0),
        ),
        (
            "a b c {d e f g|h} i, a b c {d e f g|h} i",
            ("a b c {d e f g|h} i", 8),
        ),
        ("a b c d e (f g:1.2) h, a b c d e (f g", ("a b c d e (f g:1.2) h, a b c d e (f g", 0)),
        ("a cat, a cat, a dog", ("a cat, a cat, a dog", 0)),
    ],
)
def test_remove_repeats(text: str, expected: tuple[str, int]) -> None:
    assert remove_repeats(text) == expected


def test_repeats_are_dropped_before_converting() -> None:
    copied = "1girl, red hair, smile, outdoors, garden. 1girl, red hair, smile, outdoors, garden"
    tidied = convert_prompt(SourcePrompt(copied), Target.SDXL, None)
    assert tidied.text == "1girl, red hair, smile, outdoors, garden."
    assert tidied.repeated == 6
    assert tidied.notes == (
        "Ohne Modell übernommen (schon Stichworte). Wiederholung entfernt (6 Wörter)"
    )
    seen: list[str] = []

    class Recording(FakeCaptioner):
        def rewrite(
            self, instruction: str, text: str, image: Image | None = None, sample: bool = False
        ) -> str:
            seen.append(text)
            return text.upper()

    convert_prompt(SourcePrompt(f"{SENTENCES} {SENTENCES}"), Target.FLUX, Recording())
    assert seen == [SENTENCES]


@pytest.mark.parametrize(
    ("answer", "target", "kept", "expected"),
    [
        ("woman, red umbrella, rain, sea, cinematic light", Target.SDXL, 0.8, []),
        # one run of words without commas
        ("woman red umbrella rain sea cinematic light soft focus", Target.SDXL, 0.8, ["commas"]),
        # an item like a sentence, sentence ends count as separators
        (
            "woman, rain. She holds a red umbrella and looks out at the sea, cinematic",
            Target.SDXL,
            0.8,
            ["sentences"],
        ),
        # far more words than asked, and too little content kept
        (", ".join(["red car"] * 40), Target.SDXL, 0.3, ["long", "kept"]),
        # a variant marker counts as one word
        ("woman, holding ⟦1⟧ in rain, sea", Target.SDXL, 0.8, []),
        # Flux writes sentences; only the content counts
        ("A woman stands in the rain and holds a red umbrella.", Target.FLUX, 0.4, ["kept"]),
    ],
)
def test_answer_flaws(answer: str, target: Target, kept: float, expected: list[str]) -> None:
    assert list(answer_flaws(answer, target, kept)) == expected


def test_answer_flaws_are_described_in_german() -> None:
    flaws = answer_flaws(" ".join(["word"] * 80), Target.SDXL, 0.45)
    assert list(flaws.values()) == [
        "keine Kommas",
        "80 Wörter statt höchstens 60",
        "nur 45 % des Inhalts behalten",
    ]


def test_a_flawed_answer_is_drawn_once_more(monkeypatch: pytest.MonkeyPatch) -> None:
    # the answers are judged here, not the rule for short originals
    monkeypatch.setattr("yamm.apps.prompt_manager.convert.SDXL_SHORT_WORDS", 0)
    calls: list[tuple[str, bool]] = []
    answers: list[str] = []

    class Drawing(FakeCaptioner):
        def rewrite(
            self, instruction: str, text: str, image: Image | None = None, sample: bool = False
        ) -> str:
            calls.append((instruction, sample))
            return answers.pop(0)

    source = SourcePrompt(SENTENCES)
    good = "woman stands, rain, holds red umbrella, looks at sea"
    run_on = "woman stands rain holds red umbrella looks sea quietly"

    # the second answer has no flaws: it is taken and the notes say it was drawn again
    answers[:] = [run_on, good]
    result = convert_prompt(source, Target.SDXL, Drawing())
    assert result.text == good
    assert (result.retried, result.flaws, result.candidates) == (True, (), 2)
    assert result.notes == "Neu gezogen: die erste Antwort hatte Mängel"
    first, second = calls
    assert first == (calls[0][0], False) and "not right" not in first[0]
    assert second[1] is True
    assert "Your last answer to this was not right. Separate every item" in second[0]

    # both have flaws: the proposal says so
    calls.clear()
    answers[:] = [run_on, run_on.upper()]
    result = convert_prompt(source, Target.SDXL, Drawing())
    assert (result.retried, result.flaws) == (True, ("keine Kommas",))
    assert result.notes == "Mängel (auch neu gezogen): keine Kommas"

    # a good first answer is not drawn again
    calls.clear()
    answers[:] = [good]
    result = convert_prompt(source, Target.SDXL, Drawing())
    assert (len(calls), result.retried, result.flaws, result.notes) == (1, False, (), None)


def test_keyword_items_tidy_an_answer() -> None:
    # a list by lines or numbers, labels of weights the model invented, repetitions
    assert keyword_items("- a red dress\n- (long hair:1.3)\n- red dress, Long Hair") == [
        "red dress",
        "long hair",
    ]
    assert keyword_items("1. old harbour\n2. fog") == ["old harbour", "fog"]
    # sentences and run-on items are split, joints dropped, prepositions kept
    assert keyword_items(
        "She is wearing a long green coat and a hat with feathers under the old bridge. Night."
    ) == ["wearing a long green coat", "hat with feathers under the old bridge", "Night"]
    # without a joint a variant marker starts the next item; markers always stay
    assert keyword_items("tall woman red coat black boots long scarf ⟦1⟧ ⟦2⟧") == [
        "tall woman red coat black boots long scarf",
        "⟦1⟧ ⟦2⟧",
    ]
    # labels and fences go; words of different items do not make a repetition
    assert keyword_items("```\nPrompt: red dress, long hair, red hair, dress\n```") == [
        "red dress",
        "long hair",
        "red hair",
    ]
    # items of earlier sections count as repetitions
    seen = [{"red", "coat"}]
    assert keyword_items("red coat, blue coat", seen) == ["blue coat"]
    assert seen == [{"red", "coat"}, {"blu", "coat"}]


def test_invented_items_have_no_word_of_the_original() -> None:
    original = "A knight in armor stands in the rain by the old tower"
    items = ["armored knight", "rainy", "towers", "bokeh background", "sharp focus", "⟦1⟧ glow"]
    assert invented_items(items, original) == ["bokeh background", "sharp focus"]
    # short words only match as a whole
    assert invented_items(["redwood"], "a red dress") == ["redwood"]


class Answering(FakeCaptioner):
    """Answers every request with the same text."""

    def __init__(self, answer: str) -> None:
        super().__init__()
        self.answer = answer

    def rewrite(
        self, instruction: str, text: str, image: Image | None = None, sample: bool = False
    ) -> str:
        return self.answer


def test_invented_items_are_left_out() -> None:
    from PIL import Image as PilImage

    answer = "woman stands, rain, holds red umbrella, looks at sea, bokeh, flowing fabric"
    result = convert_prompt(SourcePrompt(SENTENCES), Target.SDXL, Answering(answer))
    assert result.text == "woman stands, rain, holds red umbrella, looks at sea"
    assert result.notes == "Erfundenes entfernt: bokeh, flowing fabric"

    # with the image shown, the model may name what it sees
    seen = convert_prompt(
        SourcePrompt(SENTENCES), Target.SDXL, Answering(answer), image=PilImage.new("RGB", (8, 6))
    )
    assert seen.text == answer

    # a translation shares hardly a word with the original: nothing is taken for invented
    german = SourcePrompt("Eine Frau steht im Regen. Sie hält einen Schirm. Sie schaut aufs Meer.")
    translated = "woman, standing in rain, umbrella, looking at sea"
    assert convert_prompt(german, Target.SDXL, Answering(translated)).text == translated


def test_a_short_original_keeps_its_own_wording_when_much_is_lost() -> None:
    source = SourcePrompt(f"{SENTENCES} <lora:rain:0.8> Her coat is (bright:1.2) {{blue|green}}.")
    result = convert_prompt(source, Target.SDXL, Answering("woman, bokeh, rain, red umbrella"))
    assert result.text == (
        "woman stands in the rain, holds a red umbrella, looks at the sea, "
        "coat is (bright:1.2) {blue|green}, <lora:rain:0.8>"
    )
    assert (result.kept, result.flaws, result.retried) == (1.0, (), False)
    assert result.notes is not None and "eigener Wortlaut" in result.notes


def test_a_long_original_is_converted_in_sections() -> None:
    sections: list[tuple[str, str]] = []

    class Listing(FakeCaptioner):
        def rewrite(
            self, instruction: str, text: str, image: Image | None = None, sample: bool = False
        ) -> str:
            sections.append((instruction, text))
            return text

    def numbered(start: int, end: int) -> list[str]:
        letters = "abcdefghijkl"
        return [f"thing{letters[n // 10]}{letters[n % 10]}" for n in range(start, end)]

    # three sentences of 40 words each and a short one: three sections
    text = " ".join(", ".join(numbered(s, s + 40)).capitalize() + "." for s in (0, 40, 80))
    source = SourcePrompt(
        f"{text} She holds a (thinghh:1.3) and a {{red|blue}} lamp.", model="flux"
    )
    result = convert_prompt(source, Target.SDXL, Listing())
    assert len(sections) == 3
    assert all("one part of a longer image prompt" in instruction for instruction, _ in sections)
    assert " ".join(t for _, t in sections).lower().count("thing") == 121
    # shortened evenly: the end is there, the weight and the group are kept
    words = len(result.text.replace(",", " ").split())
    assert 70 <= words <= 80
    assert "Thingaa" in result.text and "Thingia" in result.text
    assert "(thinghh:1.3)" in result.text and "{red|blue}" in result.text
    assert result.flaws == () and not result.retried

    # one endless sentence is split at its commas
    sections.clear()
    convert_prompt(
        SourcePrompt(
            ", ".join(f"she walks past {t} and sees old {t} there" for t in numbered(0, 16)),
            model="flux",
        ),
        Target.SDXL,
        Listing(),
    )
    assert len(sections) == 3

    # Flux gets the whole text at once
    sections.clear()
    convert_prompt(source, Target.FLUX, Listing())
    assert len(sections) == 1


def test_a_very_long_original_needs_to_keep_less() -> None:
    assert least_kept(["word"] * 75, Target.SDXL) == 0.5
    assert least_kept(["word"] * 300, Target.SDXL) == 0.125
    assert least_kept(["word"] * 300, Target.FLUX) == 0.5


def test_flaws_are_stored_with_the_proposal() -> None:
    from yamm.apps.captioner.conversion import details

    class Short(FakeCaptioner):
        def rewrite(
            self, instruction: str, text: str, image: Image | None = None, sample: bool = False
        ) -> str:
            return "A woman."

    stored = details(convert_prompt(SourcePrompt(SENTENCES), Target.FLUX, Short()))
    assert (stored["flaws"], stored["retried"]) == (["nur 17 % des Inhalts behalten"], True)
    plain = details(convert_prompt(SourcePrompt(SENTENCES), Target.FLUX, FakeCaptioner()))
    assert "flaws" not in plain and "retried" not in plain
