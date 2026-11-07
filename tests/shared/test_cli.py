"""Tests for the entry point error handling."""

import pytest

from yamm.shared.cli import friendly_errors
from yamm.shared.config import ConfigError


def test_config_error_becomes_one_line(capsys: pytest.CaptureFixture[str]) -> None:
    @friendly_errors
    def main() -> None:
        raise ConfigError("Darktable.Library: environment variable USERPROFILE is not set")

    with pytest.raises(SystemExit) as info:
        main()
    assert info.value.code == 1
    assert "USERPROFILE" in capsys.readouterr().err


def test_result_and_programming_errors_pass_through() -> None:
    @friendly_errors
    def ok() -> int:
        return 3

    @friendly_errors
    def bug() -> None:
        raise KeyError("x")

    assert ok() == 3
    with pytest.raises(KeyError):
        bug()
