from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from krishicast.config import get_settings, load_crop_config
from krishicast.data.districts import build_districts

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


@pytest.fixture
def crops():
    return load_crop_config()


@pytest.fixture
def districts():
    table, _ = build_districts(FIXTURES / "tiny_districts.geojson")
    return table


@pytest.fixture
def data_dir(tmp_path, monkeypatch) -> Path:
    """A throwaway data directory wired into the settings."""
    monkeypatch.setenv("KRISHICAST_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    settings = get_settings()
    settings.ensure_dirs()
    (settings.raw_dir / "apy").mkdir()
    shutil.copy(FIXTURES / "apy_old_format.csv", settings.raw_dir / "apy")
    shutil.copy(FIXTURES / "apy_new_format.csv", settings.raw_dir / "apy")
    shutil.copy(FIXTURES / "tiny_districts.geojson", settings.raw_dir / "india_districts.geojson")
    yield settings.data_dir
    get_settings.cache_clear()
