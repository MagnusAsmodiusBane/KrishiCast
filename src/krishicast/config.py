"""Settings and static configuration.

Runtime settings come from environment variables prefixed with ``KRISHICAST_``
(or a ``.env`` file). The crop calendar lives in ``config/crops.yaml``.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KRISHICAST_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://krishicast:krishicast@localhost:5432/krishicast"
    data_dir: Path = PROJECT_ROOT / "data"
    history_start_year: int = 1997
    power_workers: int = 4
    http_timeout_s: float = 120.0

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def interim_dir(self) -> Path:
        return self.data_dir / "interim"

    @property
    def processed_dir(self) -> Path:
        return self.data_dir / "processed"

    def ensure_dirs(self) -> None:
        for d in (self.raw_dir, self.interim_dir, self.processed_dir):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


@dataclass(frozen=True)
class CropSpec:
    key: str
    names: tuple[str, ...]
    seasons: tuple[str, ...]
    production_unit: str
    force_production_unit: bool
    yield_bounds_t_ha: tuple[float, float]
    stages: dict[str, tuple[int, ...]]
    gdd_base_c: float = 10.0
    heat_threshold_c: float = 35.0

    @property
    def sowing_month(self) -> int:
        """First month of the season; earlier calendar months belong to the next year."""
        return self.stages["sowing"][0]


@dataclass(frozen=True)
class CropConfig:
    crops: dict[str, CropSpec]
    bale_tonnes: float

    def crop_for_name(self, raw_name: str) -> CropSpec | None:
        """Map a crop name as written in DES files (any case/spacing) to a crop spec."""
        needle = " ".join(str(raw_name).split()).lower()
        for spec in self.crops.values():
            if needle in (n.lower() for n in spec.names):
                return spec
        return None


def load_crop_config(path: Path | None = None) -> CropConfig:
    path = path or CONFIG_DIR / "crops.yaml"
    raw = yaml.safe_load(path.read_text())
    crops = {
        key: CropSpec(
            key=key,
            names=tuple(c["names"]),
            seasons=tuple(c["seasons"]),
            production_unit=c["production_unit"],
            force_production_unit=bool(c.get("force_production_unit", False)),
            yield_bounds_t_ha=(float(c["yield_bounds_t_ha"][0]), float(c["yield_bounds_t_ha"][1])),
            stages={stage: tuple(months) for stage, months in c["stages"].items()},
            gdd_base_c=float(c.get("gdd_base_c", 10.0)),
            heat_threshold_c=float(c.get("heat_threshold_c", 35.0)),
        )
        for key, c in raw["crops"].items()
    }
    return CropConfig(crops=crops, bale_tonnes=float(raw.get("bale_tonnes", 0.17)))
