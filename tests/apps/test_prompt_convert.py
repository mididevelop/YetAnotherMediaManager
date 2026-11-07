"""Converting prompts for other generators: the mechanical parts and cleaning answers."""

import pytest

from tests.fakes import FakeCaptioner
from yamm.apps.prompt_manager.convert import (
    ConversionError,
    SourcePrompt,
    Target,
    aspect_ratio,
    clean_answer,
    convert_prompt,
    strip_syntax,
)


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
    source = SourcePrompt("a red ball", negative="(blurry:1.4)", steps=20)
    sdxl = convert_prompt(source, Target.SDXL, FakeCaptioner())
    assert (sdxl.text, sdxl.negative, sdxl.notes) == ("A RED BALL", "blurry", None)
    flux = convert_prompt(source, Target.FLUX, FakeCaptioner())
    assert flux.negative is None and flux.notes == "Entfällt: Steps, Negativ-Prompt"


def test_empty_prompt_or_answer_is_an_error() -> None:
    with pytest.raises(ConversionError):
        convert_prompt(SourcePrompt("<lora:x:1>"), Target.SDXL, FakeCaptioner())

    class Silent(FakeCaptioner):
        def rewrite(self, instruction: str, text: str) -> str:
            return "  "

    with pytest.raises(ConversionError):
        convert_prompt(SourcePrompt("a ball"), Target.SDXL, Silent())
