"""Semantic search without a database: settings, outdated files, reading and encoding."""

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image

from tests.fakes import FakeEncoder
from tests.shared.test_thumbnails import truncated_jpeg
from yamm.apps.duplicate_finder.service import ScanProgress
from yamm.apps.semantic_search import service
from yamm.apps.semantic_search.encoder import DEFAULT_MODEL
from yamm.apps.semantic_search.service import CatalogFile, outdated, read_image
from yamm.apps.semantic_search.settings import SearchSettings
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.shared.config import BASE_DIR_KEY


def test_search_settings(tmp_path: Path) -> None:
    assert SearchSettings().auto_analyse is False  # apps built in code
    base = {BASE_DIR_KEY: str(tmp_path)}
    defaults = SearchSettings.from_config(base)
    assert defaults.model == DEFAULT_MODEL and defaults.auto_analyse is True
    assert defaults.model_dir == tmp_path / "var/cache/huggingface"
    cached = SearchSettings.from_config(base | {"CacheDir": "/data/cache"})
    assert cached.model_dir == Path("/data/cache/huggingface")
    own = SearchSettings.from_config(
        base | {"Search": {"AutoAnalyse": "Off", "ModelDir": "models", "BatchSize": "0"}}
    )
    assert (own.auto_analyse, own.model_dir, own.batch_size) == (False, tmp_path / "models", 1)
    assert ThumbnailViewerSettings.from_config(base).search == defaults


def _at(path: Path, seconds: float) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime + seconds, UTC)


def test_outdated_files(tmp_path: Path) -> None:
    files = []
    for name in ("new", "done", "changed", "half"):
        (tmp_path / name).write_bytes(b"x")
        files.append(CatalogFile(tmp_path / name, (len(files) * 10, len(files) * 10 + 1)))
    new, done, changed, half = files
    stored = {
        **dict.fromkeys(done.image_ids, _at(done.path, 1)),
        **dict.fromkeys(changed.image_ids, _at(changed.path, -1)),
        half.image_ids[0]: _at(half.path, 1),  # a Darktable version without a vector
    }
    times = {file.path: file.path.stat().st_mtime for file in files}
    assert outdated(files, stored, times) == [new, changed, half]


def test_read_image_shrinks_and_tolerates_truncated_files(tmp_path: Path) -> None:
    big = tmp_path / "big.png"
    Image.new("RGBA", (2000, 1000), (255, 0, 0, 128)).save(big)
    image = read_image(big)
    assert image.mode == "RGB" and max(image.size) <= 512

    assert read_image(truncated_jpeg(tmp_path / "broken.jpg")).mode == "RGB"

    (tmp_path / "text.jpg").write_text("no image")
    with pytest.raises(OSError):
        read_image(tmp_path / "text.jpg")


def test_encode_files_in_batches_skips_unreadable_ones(tmp_path: Path) -> None:
    files = []
    for i, colour in enumerate(["red", "blue", "green"]):
        Image.new("RGB", (8, 8), colour).save(tmp_path / f"{i}.png")
        files.append(CatalogFile(tmp_path / f"{i}.png", (i,)))
    (tmp_path / "bad.png").write_text("no image")
    files.insert(1, CatalogFile(tmp_path / "bad.png", (9,)))
    progress, encoder = ScanProgress(to_encode=4), FakeEncoder()
    encoded = service._encode_files(encoder, files, progress, None, 0.0, None, batch_size=2)
    assert [f.image_ids for f in encoded] == [(0,), (1,), (2,)]
    assert [vec.index(1.0) for vec in encoded.values()] == [0, 2, 1]
    assert (progress.encoded, progress.unreadable, progress.eta_seconds) == (3, 1, 0.0)


@pytest.mark.clip_model
def test_siglip_finds_the_described_colour() -> None:
    """The real SigLIP 2 model (``YAMM_CLIP_MODEL=1``; downloads ~1.5 GB once)."""
    from yamm.apps.semantic_search.analysis import default_encoder_factory

    encoder = default_encoder_factory(SearchSettings.from_config({BASE_DIR_KEY: os.getcwd()}))
    red, blue = encoder.encode_images([Image.new("RGB", (224, 224), c) for c in ("red", "blue")])
    assert len(red) == 768 and abs(sum(x * x for x in red) - 1) < 1e-4

    def score(text: str, image: list[float]) -> float:
        return sum(a * b for a, b in zip(encoder.encode_text(text), image, strict=True))

    assert score("ein rotes Bild", red) > score("ein rotes Bild", blue)
    assert score("a blue picture", blue) > score("a blue picture", red)


def test_file_words_split_camel_case_and_cut_glued_numbers() -> None:
    from yamm.apps.semantic_search.tag_suggestions import file_words

    assert file_words("TifaLockhart01_beach-2024.final.jpg") == (
        "tifa",
        "lockhart",
        "beach",
        "final",
    )
    assert file_words("quinn6f42387d9a_001.png") == ("quinn",)
    assert file_words("no_extension") == ("no", "extension")


def test_tags_in_file_names_longest_name_first() -> None:
    from yamm.apps.semantic_search.tag_suggestions import file_name_keys, in_file_name

    keys = file_name_keys(
        {
            1: ["Rachel Amber"],
            2: ["Rachel"],
            3: ["Strand", "beach"],  # a synonym bridges a German tag
            4: ["sw"],  # too short to look for
            5: ["2024"],  # numbers are no names
        }
    )
    assert in_file_name("rachel_amber_beach_sw_2024.jpg", keys) == {
        1: "rachel amber",
        3: "beach",
    }
    assert in_file_name("rachel-on-the-beach.png", keys) == {2: "rachel", 3: "beach"}
    assert in_file_name("beachball.jpg", keys) == {}  # whole words only


def test_prompt_phrases() -> None:
    from yamm.apps.prompt_manager.insights import clean_prompt, prompt_phrases

    text = (
        "masterpiece, (red hair:1.3), [blue eyes], <lora:detail_v2:0.8>, a woman walking"
        " slowly through the misty forest at dawn\nBREAK cat"
    )
    assert prompt_phrases(text) == {
        "masterpiece",
        "red hair",
        "blue eyes",
        "lora:detail_v2",
        "woman",
        "walking",
        "slowly",
        "through",
        "misty",
        "forest",
        "dawn",
        "cat",
    }
    assert clean_prompt("(red hair:1.3), <lora:x:0.5> cat") == "red hair , cat"


def test_phrases_leaning_to_good_or_rejected_prompts() -> None:
    from yamm.apps.prompt_manager.insights import lean_phrases

    good = [{"sharp", "portrait"}] * 10 + [{"portrait"}] * 10
    rejected = [{"blurry", "portrait"}] * 10 + [{"portrait"}] * 10
    favoured, avoided = lean_phrases(good, rejected)
    assert [p.phrase for p in favoured] == ["sharp"]  # "portrait" leans nowhere
    assert [p.phrase for p in avoided] == ["blurry"]
    assert favoured[0].good == 10 and favoured[0].rejected == 0
