"""Captioner without a model: the request to the model, reading its answers, settings."""

from pathlib import Path

import pytest

from yamm.apps.captioner.model import MAX_HINT, CallTiming, Caption, instruction, parse_caption
from yamm.apps.captioner.settings import DEFAULT_MODEL, CaptionSettings


def test_answers_are_read_in_both_languages() -> None:
    assert parse_caption("Titel: Roter Ball\nBeschreibung: Ein roter Ball liegt im Gras.") == (
        Caption("Roter Ball", "Ein roter Ball liegt im Gras.")
    )
    assert parse_caption("Title: Red ball.\n\nDescription: A red ball\nlies in the grass.") == (
        Caption("Red ball", "A red ball lies in the grass.")
    )
    # Markdown, quotes and blank lines as small models like to write them
    answer = "**Titel:** „Am Meer“\n\n**Beschreibung:** Wellen am Strand.\n"
    assert parse_caption(answer) == Caption("Am Meer", "Wellen am Strand.")


def test_answers_without_labels_become_the_description() -> None:
    assert parse_caption("  A dog on a sofa. ") == Caption(None, "A dog on a sofa.")
    assert parse_caption("Titel: Nur ein Titel") == Caption("Nur ein Titel", None)
    assert parse_caption("") == Caption(None, None)
    long = parse_caption("Titel: " + "Wort " * 60)
    assert long.title is not None and len(long.title) <= 122 and long.title.endswith("…")


def test_the_prompt_is_a_hint_in_the_request() -> None:
    plain = instruction("de")
    assert plain.startswith("Beschreibe dieses Bild auf Deutsch") and "Prompt" not in plain
    hinted = instruction("en", "a  red\nball")
    assert "«a red ball»" in hinted and hinted.endswith(instruction("en"))
    assert instruction("de", "   ") == plain
    cut = instruction("de", "x " * MAX_HINT)
    assert "…»" in cut and len(cut) < len(plain) + MAX_HINT + 200


def test_settings_from_the_config(tmp_path: Path) -> None:
    assert CaptionSettings.from_config({}).model == DEFAULT_MODEL
    config = {
        "_base_dir": str(tmp_path),
        "CacheDir": "cache",
        "Captions": {"Language": "EN", "ImageSize": "640", "Model": "some/vlm"},
    }
    settings = CaptionSettings.from_config(config)
    assert (settings.language, settings.image_size, settings.model) == ("en", 640, "some/vlm")
    assert settings.model_dir.name == "huggingface"
    # converting prompts: one candidate, without the image unless asked for
    assert (settings.convert_candidates, settings.convert_with_image) == (1, False)
    assert settings.convert_examples == 0
    converting = CaptionSettings.from_config(
        {"Captions": {"ConvertCandidates": "3", "ConvertWithImage": "On"}}
    )
    assert (converting.convert_candidates, converting.convert_with_image) == (3, True)
    with pytest.raises(ValueError, match="Language"):
        CaptionSettings.from_config({"Captions": {"Language": "fr"}})


def test_model_calls_are_timed_and_slow_ones_recognised() -> None:
    # the server's probe: 6 threads busy, little kernel time
    normal = CallTiming("rewrite", 128.0, 746.0, 12.5, 160, 6)
    assert not normal.slow
    assert normal.message() == (
        "model call (rewrite): 128.0 s, 160 tokens (1.25/s), 5.9 of 6 cores, kernel 2%"
    )
    # the slow phase: 1.4 cores, the kernel three times the computation
    assert CallTiming("rewrite, drawn", 2400.0, 840.0, 2520.0, 160, 6).slow
    # few cores alone, or much kernel time alone
    assert CallTiming("ask", 60.0, 120.0, 6.0, 20, 6).slow
    assert CallTiming("ask", 60.0, 200.0, 100.0, 20, 6).slow
    # short calls are never reported, nor is a call without time
    assert not CallTiming("ask", 5.0, 1.0, 4.0, 5, 6).slow
    assert CallTiming("ask", 0.0, 0.0, 0.0, 0, 6).cores == 0.0
