"""The safety nets that keep tests away from the real ``yamm`` database."""

import pytest

from tests.db import drop_databases, recreate_database, run_async, with_database
from yamm.shared.database import DatabaseSettings, create_engine


def test_recreate_refuses_real_database() -> None:
    url = DatabaseSettings().url  # .../yamm
    with pytest.raises(ValueError, match="refusing to recreate 'yamm'"):
        run_async(recreate_database(url))


def test_engines_on_real_database_are_blocked() -> None:
    with pytest.raises(AssertionError, match="test tried to use database 'yamm'"):
        create_engine(DatabaseSettings())
    engine = create_engine(DatabaseSettings(url=with_database(DatabaseSettings().url, "x_test")))
    assert engine.url.database == "x_test"


def test_drop_refuses_real_database() -> None:
    url = DatabaseSettings().url
    with pytest.raises(ValueError, match=r"refusing to drop \['yamm'\]"):
        run_async(drop_databases(url, {"yamm", "x_test"}))
