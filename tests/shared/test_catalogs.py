"""Catalog names, the catalog in use and config parsing (no database needed)."""

from pathlib import Path

import pytest

from yamm.shared.catalogs import CatalogError, CatalogSettings, normalise_hidden_dirs
from yamm.shared.config import BASE_DIR_KEY
from yamm.shared.database import DatabaseSettings

BASE = DatabaseSettings(url="postgresql+asyncpg://yamm:secret@db.local:5433/yamm")


def test_database_names() -> None:
    settings = CatalogSettings(BASE)
    assert settings.database_name("Privat") == "yamm_privat"
    assert settings.database_name("  Bilder für Ärger!  ") == "yamm_bilder_fuer_aerger"
    assert settings.database_name("Café Crème") == "yamm_cafe_creme"
    # the test suite drops databases ending in _test/_e2e: never name a catalog like that
    assert settings.database_name("Test") == "yamm_test_cat"
    assert settings.database_name("UI e2e") == "yamm_ui_e2e_cat"
    assert len(settings.database_name("x" * 200)) <= 63
    with pytest.raises(CatalogError, match="no usable"):
        settings.database_name("!!!")
    # tests give their catalogs a disposable suffix
    assert CatalogSettings(BASE, suffix="_test").database_name("Test") == "yamm_test_test"


def test_which_databases_are_catalogs() -> None:
    settings = CatalogSettings(BASE)
    assert settings.is_catalog_database("yamm")
    assert settings.is_catalog_database("yamm_privat")
    assert settings.is_catalog_database("yamm_test_cat")
    assert not settings.is_catalog_database("yamm_test")
    assert not settings.is_catalog_database("yamm_reset_test")
    assert not settings.is_catalog_database("postgres")
    assert not settings.is_catalog_database("yammy")


def test_settings_for_keeps_server_and_credentials() -> None:
    url = CatalogSettings(BASE).settings_for("yamm_privat").url
    assert url == "postgresql+asyncpg://yamm:secret@db.local:5433/yamm_privat"


def test_catalog_in_use(tmp_path: Path) -> None:
    settings = CatalogSettings(BASE, state_file=tmp_path / "var" / "catalog.json")
    assert settings.active() == "yamm"
    settings.set_active("yamm_privat")
    assert settings.active() == "yamm_privat"
    settings.set_active("postgres")  # not a catalog name: ignored when read
    assert settings.active() == "yamm"
    settings.state_file.write_text("{broken")  # type: ignore[union-attr]
    assert settings.active() == "yamm"
    CatalogSettings(BASE).set_active("yamm_privat")  # no state file: no-op


def test_from_config(tmp_path: Path) -> None:
    config = {
        BASE_DIR_KEY: str(tmp_path),
        "Database": {"Url": BASE.url, "CatalogSuffix": "_test", "CatalogStateFile": "s.json"},
    }
    settings = CatalogSettings.from_config(config)
    assert settings.base.url == BASE.url and settings.suffix == "_test"
    assert settings.state_file == tmp_path / "s.json"
    assert CatalogSettings.from_config({BASE_DIR_KEY: str(tmp_path)}).state_file == (
        tmp_path / "var" / "catalog.json"
    )


def test_hidden_dirs_are_normalised() -> None:
    assert normalise_hidden_dirs([" /b/ ", "/a", "/b", "/a//c"]) == ["/a", "/a/c", "/b"]
    assert normalise_hidden_dirs([]) == []
    for bad in ("relative/dir", "/", ""):
        with pytest.raises(CatalogError, match="absolute"):
            normalise_hidden_dirs([bad])
    with pytest.raises(CatalogError, match="at most"):
        normalise_hidden_dirs([f"/d/{i}" for i in range(1001)])
