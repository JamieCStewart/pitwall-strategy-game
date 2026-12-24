"""Everything a race needs to know, as plain typed objects. The caller fills these in."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Floats = NDArray[np.float64]
Ints = NDArray[np.int64]
Bools = NDArray[np.bool_]

SOFT, MEDIUM, HARD = 0, 1, 2
COMPOUNDS = ("SOFT", "MEDIUM", "HARD")
PUSH, NORMAL, CONSERVE = 0, 1, 2
GREEN, SAFETY_CAR, VSC = 0, 1, 2


@dataclass(frozen=True)
class Table:
    """A distribution given by its quantiles."""

    chance: Floats
    value: Floats

    def draw(self, uniform: Floats) -> Floats:
        return np.asarray(np.interp(uniform, self.chance, self.value), float)


@dataclass(frozen=True)
class TyreParams:
    """Indexed by compound."""

    offset_s: Floats
    wear_s_per_lap: Floats
    cliff_age: Floats
    cliff_s_per_lap: Floats
    race_spread: float
    """How much wear differs between races, as a share of the usual wear."""


@dataclass(frozen=True)
class CarParams:
    """Indexed by car."""

    name: tuple[str, ...]
    team: Ints
    pace_pct: Floats
    """Gap to the fastest car."""
    spread_pct: Floats
    """Lap-to-lap variation."""


@dataclass(frozen=True)
class PitParams:
    entry_fraction: float
    exit_fraction: float
    loss_s: float
    """Total time lost by a green-flag stop with a typical stationary time."""
    caution_ratio: Floats
    """Indexed by track status."""
    typical_stop_s: float
    stop_s: Table
    slow_chance: float
    slow_stop_s: Table


@dataclass(frozen=True)
class CautionParams:
    """Safety car, then VSC."""

    lap_1_chance: Floats
    chance_per_lap: Floats
    seconds: tuple[Table, Table]
    lap_time_ratio: Floats


@dataclass(frozen=True)
class VariationParams:
    race_day_sd_pct: float
    shape: Table
    slow_chance: float
    slow_least_pct: float
    slow_mean_pct: float


@dataclass(frozen=True)
class FollowingParams:
    """Time lost behind another car is not listed here. It comes out of being held up, and matches
    the fitted loss; adding that loss as well would count it twice."""

    min_gap_s: float
    settle_gap_s: tuple[float, float]
    """A held-up car sits this far back, drawn from this range."""
    settle_laps: int
    """How many laps it keeps to that gap before another is drawn."""
    press_s: float
    """Seconds closer it sits for each second a lap it is quicker."""
    settle_rate: float
    """The most pace it gives up to drop back to that gap."""
    queue_gap_s: float
    pass_gap_s: float
    pass_intercept: float
    """At equal pace, one second behind."""
    pass_slope: float
    pass_gap_slope: float
    pass_s: float


@dataclass(frozen=True)
class StartParams:
    extra_s: float
    spacing_s: float
    grid_gap_s: float
    gained: tuple[Table, ...]
    """Places gained on lap 1, by grid position."""


@dataclass(frozen=True)
class ModeParams:
    """Indexed by pace mode."""

    lap_time_s: Floats
    tyre_wear: Floats
    slow_chance: Floats


@dataclass(frozen=True)
class RaceParams:
    laps: int
    step_s: float
    base_lap_s: float
    fuel_s: float
    """Time a full tank costs per lap at the start."""
    tyres: TyreParams
    cars: CarParams
    pit: PitParams
    cautions: CautionParams
    variation: VariationParams
    following: FollowingParams
    start: StartParams
    modes: ModeParams
    retire_lap_1: float
    retire_per_lap: float

    @property
    def nominal_lap_s(self) -> float:
        """A typical racing lap, used to turn odds per lap into odds over time."""
        return self.base_lap_s + self.fuel_s / 2
