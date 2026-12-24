"""How much tyre wear differs from one race to the next at the same track.

Every car in a race shares the day's track surface and weather, so one factor scales the wear of all
compounds. A track's two training races each get a factor, against the wear fitted to both together.
Those differ partly because each is measured from few laps, and that part is taken out.
"""

from dataclasses import dataclass

import numpy as np
import polars as pl

from f1game.models.config import ModelConfig
from f1game.models.estimate import Estimate, least_squares
from f1game.models.laptime import LapFit, fit_laps, fuel_effect


@dataclass(frozen=True)
class Factor:
    track: str
    year: int
    value: float
    error: float


def race_factor(laps: pl.DataFrame, track: LapFit) -> tuple[float, float]:
    """One race's wear as a multiple of its track's, with its standard error."""
    laps = laps.filter(
        pl.col("compound").is_in(list(track.wear)) & pl.col("tyre_age").is_not_null()
    )
    compound, driver = laps["compound"].to_numpy(), laps["driver_number"].to_numpy()
    expected = np.array([track.wear[c][0] for c in compound]) * laps["tyre_age"].to_numpy()
    # Each car keeps its own level, and each compound its own offset, as in the main fit.
    drivers, compounds = np.unique(driver), np.unique(compound)
    x = np.column_stack(
        [expected]
        + [(driver == d).astype(float) for d in drivers]
        + [(compound == c).astype(float) for c in compounds[1:]]
    )
    y = laps["lap_time_s"].to_numpy() - fuel_effect(laps, track.fuel_s_per_kg, track.fuel_kg)
    stints = list(zip(laps["driver_number"], laps["stint"], strict=True))
    beta, covariance = least_squares(x, y, stints)
    return float(beta[0]), float(covariance[0, 0] ** 0.5)


def race_factors(laps: pl.DataFrame, config: ModelConfig) -> list[Factor]:
    """Factors for every track with a dry race in each training year."""
    clean = laps.filter(
        pl.col("usable") & pl.col("clean_air") & pl.col("year").is_in(config.training_years)
    )
    found = []
    for (circuit,), rows in clean.group_by(["circuit"], maintain_order=True):
        if rows["year"].n_unique() < len(config.training_years):
            continue
        track = fit_laps(
            rows, config, min_compound_laps=config.tyres.min_laps_to_fit, traffic=False
        )
        for (year,), race in rows.group_by(["year"], maintain_order=True):
            found.append(Factor(str(circuit), int(str(year)), *race_factor(race, track)))
    return sorted(found, key=lambda f: (f.track, f.year))


def spread(factors: list[Factor]) -> Estimate:
    """Standard deviation of the factor between races, beyond measurement error."""
    pairs: dict[str, list[Factor]] = {}
    for f in factors:
        pairs.setdefault(f.track, []).append(f)
    apart = np.array([p[-1].value - p[0].value for p in pairs.values()])
    noise = np.array([p[-1].error ** 2 + p[0].error ** 2 for p in pairs.values()])
    if len(apart) < 2:
        raise ValueError("wear needs at least two tracks with a dry race in each training year")

    def between(chosen: np.ndarray[tuple[int], np.dtype[np.int64]]) -> float:
        # Two races each vary, so their difference has twice the variance of one.
        d, w = apart[chosen], 1 / noise[chosen]
        return float(max(0.0, ((w * d**2).sum() - len(d)) / (2 * w.sum())) ** 0.5)

    rng, n = np.random.default_rng(0), len(apart)
    again = [between(rng.integers(n, size=n)) for _ in range(1000)]
    return Estimate(
        between(np.arange(n)),
        float(np.std(again)),
        n,
        "pooled",
        "tracks, one race in each training year; share of normal wear",
    )
