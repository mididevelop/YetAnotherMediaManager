"""Converting prompts for other generators: the mechanical parts and cleaning answers."""

import pytest

from tests.fakes import FakeCaptioner
from yamm.apps.prompt_manager.convert import (
    ConversionError,
    MidjourneyParameters,
    SourcePrompt,
    Style,
    Target,
    apply_weights,
    aspect_ratio,
    clean_answer,
    convert_prompt,
    needs_model,
    prompt_style,
    protect,
    restore,
    split_midjourney,
    split_parts,
    strip_syntax,
    tidy_keywords,
    weighted_phrases,
)

#: a prompt in sentences: converting it for SDXL needs the model
SENTENCES = "A woman stands in the rain. She holds a red umbrella and looks at the sea."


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
    assert (sdxl.text, sdxl.negative, sdxl.notes) == (SENTENCES.upper(), "(blurry:1.4)", None)
    assert sdxl.rewritten
    flux = convert_prompt(source, Target.FLUX, FakeCaptioner())
    assert flux.negative is None and flux.notes == "Entfällt: Steps, Negativ-Prompt"


def test_empty_prompt_or_answer_is_an_error() -> None:
    with pytest.raises(ConversionError):
        convert_prompt(SourcePrompt("<lora:x:1>"), Target.SDXL, FakeCaptioner())

    class Silent(FakeCaptioner):
        def rewrite(self, instruction: str, text: str) -> str:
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
        def rewrite(self, instruction: str, text: str) -> str:
            seen.append(instruction)
            return text.upper()

    for target in Target:
        result = convert_prompt(source, target, Recording())
        assert "{red|blue}" in result.text and "__place__" in result.text, target
    assert all("⟦1⟧" in instruction for instruction in seen)

    class Forgetful(FakeCaptioner):
        def rewrite(self, instruction: str, text: str) -> str:
            return "a woman with an umbrella"

    lost = convert_prompt(source, Target.FLUX, Forgetful())
    assert lost.text == "a woman with an umbrella, {red|blue}, __place__"
    assert lost.notes == "Variantengruppen angehängt"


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


def test_sentences_for_sdxl_keep_weights_and_loras() -> None:
    source = SourcePrompt(
        "A woman with (red hair:1.3) stands in the rain. She holds a [red] umbrella. "
        "<lora:wet:0.6>, <lora:wet:0.6>"
    )

    class Keywords(FakeCaptioner):
        def rewrite(self, instruction: str, text: str) -> str:
            return "woman, red hair, rain, red umbrella."

    sdxl = convert_prompt(source, Target.SDXL, Keywords())
    assert sdxl.text == "woman, (red hair:1.3), rain, (red:0.91) umbrella, <lora:wet:0.6>"
    assert sdxl.notes == "LoRAs übernommen – passen sie zum Zielmodell?"
    flux = convert_prompt(source, Target.FLUX, Keywords())
    assert "(" not in flux.text and "lora" not in flux.text
    assert flux.notes == "Entfällt: LoRA-Tags"
