"""Prompt sidecar parser: the three layouts and their quirks."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from yamm.apps.prompt_manager.parser import (
    FORMAT_CANONICAL,
    FORMAT_LEGACY,
    FORMAT_TORNADO,
    NotAPromptError,
    PromptParseError,
    load_prompt_file,
    parse_prompt_dict,
    sidecar_key,
    text_hash,
)

EXAMPLES = sorted((Path(__file__).parents[2] / "json_prompt_examples").glob("*.json"))
META = {"id": "mjao6rqth24gfw", "date": 1766015762937, "rating": 0, "w": 768, "h": 512}


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_examples_parse(path: Path) -> None:
    prompt, raw = load_prompt_file(path)
    assert prompt.effective
    assert prompt.width and prompt.height
    assert prompt.key
    assert isinstance(raw, dict)


def test_legacy_with_starter_ending_and_string_numbers() -> None:
    prompt = parse_prompt_dict(
        {
            "meta": META,
            "info": {
                "prompt": "  a cat\n on a  mat ",
                "starter": "Photo of",
                "ending": "",
                "negativePrompt": "",
                "seed": "68126",
                "guidanceScale": "7",
            },
        }
    )
    assert prompt.format == FORMAT_LEGACY
    assert (prompt.core, prompt.starter, prompt.ending) == ("a cat on a mat", "Photo of", None)
    assert prompt.effective == "Photo of a cat on a mat"
    assert prompt.effective_hash == text_hash("Photo of a cat on a mat")
    assert (prompt.negative, prompt.seed, prompt.cfg_scale) == (None, 68126, 7.0)
    assert (prompt.width, prompt.height, prompt.key) == (768, 512, "mjao6rqth24gfw")
    assert prompt.generated_at == datetime.fromtimestamp(1766015762.937, UTC)


def test_legacy_seed_suffix_midjourney_prefix_and_on_insert() -> None:
    prompt = parse_prompt_dict(
        {
            "meta": META,
            "info": {
                "prompt": "Midjourney-style prompt: a braid (seed:::1234)",
                "onInsert": "() => insertTaskFromText(saveText)",
            },
        }
    )
    assert (prompt.core, prompt.seed) == ("a braid", 1234)


def test_canonical() -> None:
    prompt = parse_prompt_dict(
        {
            "meta": META,
            "prompt": {
                "core": "a dog",
                "starter": None,
                "ending": "8k",
                "negative": "blurry",
                "effective": "ignored, recomputed",
            },
            "src": "/somewhere/else.json",
            "gen": {"model": "sdxl", "sampler": "Euler a", "seed": 5, "steps": 30, "cfgScale": 6},
        }
    )
    assert prompt.format == FORMAT_CANONICAL
    assert prompt.effective == "a dog 8k"
    assert (prompt.negative, prompt.model, prompt.sampler) == ("blurry", "sdxl", "Euler a")
    assert (prompt.seed, prompt.steps, prompt.cfg_scale) == (5, 30, 6.0)


def test_tornado() -> None:
    prompt = parse_prompt_dict(
        {
            "filename": "2026-04-19T19-16-33.png",
            "generated": "2026-04-19T19:16:33.442Z",
            "prompt": "a mountain",
            "negativePrompt": "",
            "model": "stable-diffusion-xl",
            "seed": "953197125",
            "cfgScale": 7,
            "sampler": "Euler a",
            "resolution": "768x512",
            "denoise": "",
        }
    )
    assert prompt.format == FORMAT_TORNADO
    assert prompt.key == "2026-04-19T19-16-33"
    assert (prompt.width, prompt.height, prompt.seed) == (768, 512, 953197125)
    assert prompt.generated_at == datetime(2026, 4, 19, 19, 16, 33, 442000, UTC)
    # filename without extension is kept as is
    assert parse_prompt_dict({"filename": "2026-07-26T13-02-49", "prompt": "x"}).key == (
        "2026-07-26T13-02-49"
    )


@pytest.mark.parametrize(
    "data",
    [[], {"format": "yamm-catalog-export", "images": []}, {"meta": META, "info": {"prompt": " "}}],
)
def test_not_a_prompt(data: object) -> None:
    with pytest.raises(NotAPromptError):
        parse_prompt_dict(data)


def test_invalid_json(tmp_path: Path) -> None:
    (tmp_path / "x.json").write_text("{broken")
    with pytest.raises(PromptParseError):
        load_prompt_file(tmp_path / "x.json")
    (tmp_path / "y.json").write_text(json.dumps({"prompt": "ok"}))
    assert load_prompt_file(tmp_path / "y.json")[0].core == "ok"


def test_invalid_characters_are_tolerated(tmp_path: Path) -> None:
    # raw line breaks and tabs inside texts, as some generators write them
    (tmp_path / "nl.json").write_text(
        '{"meta": {"id": "a"}, "info": {"prompt": "line one\nline\ttwo"}}'
    )
    prompt, _ = load_prompt_file(tmp_path / "nl.json")
    assert (prompt.core, prompt.key) == ("line one line two", "a")
    # a byte order mark, NUL characters and bytes that are no UTF-8 (Windows-1252)
    content = '{"prompt": "caf\xe9 \\u0000bar", "filename": "x.png"}'.encode("cp1252")
    (tmp_path / "bom.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"prompt": "ok"}).encode())
    (tmp_path / "w.json").write_bytes(content)
    assert load_prompt_file(tmp_path / "bom.json")[0].core == "ok"
    prompt, raw_data = load_prompt_file(tmp_path / "w.json")
    assert prompt.core == "café bar" and raw_data["prompt"] == "café bar"


def test_sidecar_key() -> None:
    assert sidecar_key(Path("/a/abc.info.json")) == "abc"
    assert sidecar_key(Path("/a/abc.JSON")) == "abc"
    assert sidecar_key(Path("/a/x.y.json")) == "x.y"


def test_date_zero_means_no_date() -> None:
    prompt = parse_prompt_dict({"meta": META | {"date": 0}, "info": {"prompt": "x"}})
    assert prompt.generated_at is None


def test_typographic_quotes_become_straight_ones() -> None:
    from yamm.apps.prompt_manager.queries import normalize_query

    assert normalize_query("„verlassener Ort“ -nacht") == '"verlassener Ort" -nacht'
    assert normalize_query("“golden hour” «snow»") == '"golden hour" "snow"'
    assert normalize_query("don’t") == "don’t"  # apostrophes stay
