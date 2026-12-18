"""Prompt families without a database: words, grouping, changes."""

import pytest

from yamm.apps.prompt_manager import families
from yamm.apps.prompt_manager.families import (
    Change,
    changes,
    find_families,
    prompt_words,
    shingles,
    similarity,
)

BASE = "portrait of a young woman with red hair in a sunny park, soft light, film grain"


def test_words_keep_variant_groups_and_drop_loras_and_weights() -> None:
    assert prompt_words("(red hair:1.3), <lora:x:0.8> {a cat|two dogs} it's") == [
        "red",
        "hair",
        "{a cat|two dogs}",
        "it's",
    ]


def test_similarity_of_word_pairs() -> None:
    a = shingles(["a", "b", "c"])
    assert a == {"a b", "b c"}
    assert similarity(a, shingles(["a", "b", "d"])) == pytest.approx(1 / 3)
    assert shingles(["one"]) == {"one"}
    assert similarity(frozenset(), frozenset()) == 0.0


def _texts() -> dict[str, list[str]]:
    texts = {
        "a": BASE,
        "b": BASE.replace("red hair", "blue hair"),
        "c": BASE.replace("sunny park", "rainy street"),
        "x": "a castle on a hill at night, dramatic clouds, oil painting",
        "y": "a castle on a hill at dawn, dramatic clouds, oil painting",
        "z": "macro photo of a beetle",
    }
    return {k: prompt_words(v) for k, v in texts.items()}


def test_families_by_pairs() -> None:
    assert find_families(_texts()) == [["a", "b", "c"], ["x", "y"]]


def test_families_by_signatures(monkeypatch: pytest.MonkeyPatch) -> None:
    # past PAIRWISE_UP_TO the buckets of the signatures find the same families
    monkeypatch.setattr(families, "PAIRWISE_UP_TO", 0)
    assert find_families(_texts()) == [["a", "b", "c"], ["x", "y"]]


def test_changes_word_by_word() -> None:
    reference = prompt_words("A young woman, red hair, {a cat|a dog}")
    other = prompt_words("a young Woman with blue hair, a dog, smiling")
    assert changes(reference, other) == [
        Change("red", "with blue"),
        Change("{a cat|a dog}", "a dog smiling"),
    ]
    assert changes(reference, prompt_words("A YOUNG woman; red hair {a cat|a dog}")) == []
