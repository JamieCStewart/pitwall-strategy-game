"""Settings and assumptions for model fitting."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parents[3]


@dataclass(frozen=True)
class Fuel:
    s_per_kg: float
    start_kg: float
    sensitivity_s_per_kg: list[float]


@dataclass(frozen=True)
class Tyres:
    min_laps: int
    min_laps_to_fit: int
    cliff_s_per_lap: float
    cliff_longest_stints: int
    cliff_share_of_longest: float
    cliff_min_stints: int
    thin_soft_wear_ratio: float


@dataclass(frozen=True)
class Pace:
    min_laps: int
    min_races: int


@dataclass(frozen=True)
class Traffic:
    close_gap_s: float
    near_gap_s: float


@dataclass(frozen=True)
class ModelConfig:
    tracks: list[str]
    training_years: list[int]
    held_out: list[str]
    """Tracks whose later races are kept for testing, playable or not."""
    base_lap_year: int
    fuel: Fuel
    tyres: Tyres
    pace: Pace
    traffic: Traffic
    slow_lap_scales: float
    overtake_max_gap_s: float
    slow_stop_s: float
    plausible: dict[str, list[float]]
    all_races: dict[str, float]
    """Rates measured on every dry race, for checks made with a small download."""


def load_model_config(path: Path = ROOT / "config" / "models.toml") -> ModelConfig:
    raw = tomllib.loads(path.read_text())
    return ModelConfig(
        tracks=raw["tracks"],
        training_years=raw["training_years"],
        held_out=raw["held_out"],
        base_lap_year=raw["base_lap_year"],
        fuel=Fuel(**raw["fuel"]),
        tyres=Tyres(**raw["tyres"]),
        pace=Pace(**raw["pace"]),
        traffic=Traffic(**raw["traffic"]),
        slow_lap_scales=raw["variation"]["slow_lap_scales"],
        overtake_max_gap_s=raw["overtaking"]["max_gap_s"],
        slow_stop_s=raw["pit"]["slow_stop_s"],
        plausible=raw["plausible"],
        all_races=raw["all_races"],
    )
