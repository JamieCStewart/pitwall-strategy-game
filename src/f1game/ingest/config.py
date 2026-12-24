"""Settings and folder locations for the ingest step."""

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parents[3]
RAW_DIR = ROOT / "data" / "raw"
CLEAN_DIR = ROOT / "data" / "clean"
REPORTS_DIR = ROOT / "reports"


@dataclass(frozen=True)
class DownloadConfig:
    base_url: str
    requests_per_minute: int
    max_attempts: int
    timeout_seconds: float


@dataclass(frozen=True)
class CleanConfig:
    clean_air_gap_s: float
    outlier_mads: float
    outlier_min_scale_s: float
    outlier_min_laps: int
    outlier_max_ratio: float


@dataclass(frozen=True)
class ReportConfig:
    tracks: list[str]
    training_years: list[int]
    test_years: list[int]
    min_usable_laps: int
    min_clean_air_laps: int
    min_compound_laps: int
    min_compounds: int


@dataclass(frozen=True)
class SmallConfig:
    """The few races a prototype needs, to save downloading them all."""

    training_tracks: list[str]
    training_years: list[int]
    test_tracks: list[str]
    test_years: list[int]

    def wants(self, session: dict[str, Any]) -> bool:
        track, year = session["circuit_short_name"], session["year"]
        return (track in self.training_tracks and year in self.training_years) or (
            track in self.test_tracks and year in self.test_years
        )


@dataclass(frozen=True)
class HeldBack:
    """Test races that stay undownloaded until the model is final."""

    tracks: list[str]
    years: list[int]

    def holds(self, session: dict[str, Any]) -> bool:
        return session["circuit_short_name"] in self.tracks and session["year"] in self.years


def load_held_back(path: Path = ROOT / "config" / "ingest.toml") -> HeldBack:
    return HeldBack(**tomllib.loads(path.read_text())["held_back"])


def load_small_config(path: Path = ROOT / "config" / "ingest.toml") -> SmallConfig:
    return SmallConfig(**tomllib.loads(path.read_text())["small"])


def load_report_config(path: Path = ROOT / "config" / "ingest.toml") -> ReportConfig:
    return ReportConfig(**tomllib.loads(path.read_text())["report"])


def load_config(
    path: Path = ROOT / "config" / "ingest.toml",
) -> tuple[DownloadConfig, CleanConfig]:
    raw = tomllib.loads(path.read_text())
    return DownloadConfig(**raw["download"]), CleanConfig(**raw["clean"])
