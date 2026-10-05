from pathlib import Path

import pytest

from yamm.apps.prompt_manager.parser import load_prompt_file

EXAMPLES = sorted((Path(__file__).parents[2] / "json_prompt_examples").glob("*.json"))


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_examples_parse(path: Path) -> None:
    prompt = load_prompt_file(path)
    assert prompt.text
    assert prompt.width and prompt.height
