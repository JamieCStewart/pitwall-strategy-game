"""Run every fit and collect the parameters."""

from dataclasses import dataclass, fields, is_dataclass
from typing import Any

import polars as pl

from f1game.models.config import ModelConfig
from f1game.models.data import RaceData, is_test, is_training
from f1game.models.estimate import Estimate
from f1game.models.events import (
    CAUTIONS,
    CautionModel,
    OvertakingModel,
    PitModel,
    RetirementModel,
    fit_caution,
    fit_lap_1,
    fit_overtaking,
    fit_pit,
    fit_retirements,
    fit_start,
    overtaking_chances,
)
from f1game.models.laptime import (
    LapFit,
    SeasonPace,
    TyreModel,
    Variation,
    fit_each_race,
    fit_pace,
    fit_traffic,
    fit_tyres,
    fit_variation,
    residuals,
    track_base,
)
from f1game.models.race_wear import race_factors, spread

VERSION = 5


@dataclass(frozen=True)
class Models:
    training: RaceData
    base_s: dict[str, Estimate]
    tyres: dict[str, dict[str, TyreModel]]
    race_wear_spread: Estimate
    track_fits: dict[str, LapFit]
    fuel_sensitivity: dict[float, dict[str, dict[str, TyreModel]]]
    traffic: dict[str, Estimate]
    pace: dict[int, SeasonPace]
    variation: Variation
    pit: PitModel
    overtaking: OvertakingModel
    overtaking_pairs: pl.DataFrame
    cautions: dict[str, CautionModel]
    retirements: RetirementModel
    lap_1: dict[str, dict[str, int]]
    start: tuple[Estimate, Estimate]


def fit_all(data: RaceData, config: ModelConfig) -> Models:
    """SPEC 7: training races for everything, plus 2025 races away from the chosen tracks for
    driver pace, driver variation and stationary times. The test races are never read."""
    allowed = data.where(~is_test(config))
    training = data.where(is_training(config))
    races = fit_each_race(allowed.laps, config)
    training_keys = set(training.races["session_key"])
    pace = fit_pace(races, allowed.laps, config)
    track_fits, tyres = fit_tyres(training.laps, config)
    pairs = overtaking_chances(training.laps, races, config.overtake_max_gap_s)
    return Models(
        training=training,
        base_s={
            t: track_base(track_fits[t], t, training.laps, pace, config) for t in config.tracks
        },
        tyres=tyres,
        race_wear_spread=spread(race_factors(training.laps, config)),
        track_fits=track_fits,
        fuel_sensitivity={
            rate: fit_tyres(training.laps, config, rate)[1]
            for rate in config.fuel.sensitivity_s_per_kg
        },
        traffic=fit_traffic(
            {k: f for k, f in races.items() if k in training_keys},
            int(training.laps["usable"].sum()),
        ),
        pace=pace,
        variation=fit_variation(residuals(races, allowed.laps, config), config),
        pit=fit_pit(training, allowed, races, config),
        overtaking=fit_overtaking(pairs, config),
        overtaking_pairs=pairs,
        cautions={s: fit_caution(training, s, config) for s in CAUTIONS},
        retirements=fit_retirements(training),
        lap_1=fit_lap_1(training),
        start=fit_start(training, races),
    )


def plausibility_flags(models: Models, config: ModelConfig) -> list[str]:
    """Values with a surprising sign or size. They are reported and left as fitted."""
    flags = []

    def check(name: str, rule: str, estimate: Estimate) -> None:
        low, high = config.plausible[rule]
        if low <= estimate.value <= high:
            return
        edge = low if estimate.value < low else high
        error = estimate.uncertainty or 0.0
        noise = "within" if abs(estimate.value - edge) <= 2 * error else "beyond"
        flags.append(
            f"{name} is {estimate.value:.3g} ± {error:.2g}, outside {low:g} to {high:g} "
            f"({noise} two standard errors)"
        )

    for track, compounds in models.tyres.items():
        for compound, tyre in compounds.items():
            check(f"{track} {compound} wear", "wear_s_per_lap", tyre.wear_s_per_lap)
        check(f"{track} SOFT offset", "soft_offset_s", compounds["SOFT"].offset_s)
        check(f"{track} HARD offset", "hard_offset_s", compounds["HARD"].offset_s)
        for softer, harder in (("SOFT", "MEDIUM"), ("MEDIUM", "HARD")):
            a, b = compounds[softer].wear_s_per_lap, compounds[harder].wear_s_per_lap
            if a.value < b.value:
                flags.append(
                    f"{track}: {softer} wears more slowly than {harder} "
                    f"({a.value:.3f} against {b.value:.3f} s per lap)"
                )
            if compounds[softer].cliff_age.value > compounds[harder].cliff_age.value:
                flags.append(f"{track}: the assumed {softer} cliff comes later than {harder}")
        check(f"{track} pit loss", "pit_loss_s", models.pit.green_loss_s[track])
    for status, ratio in models.pit.caution_ratio.items():
        check(f"{status} pit loss ratio", "caution_pit_ratio", ratio)
    for name, estimate in models.traffic.items():
        check(f"{name} traffic loss", "traffic_s", estimate)
    if models.traffic["near"].value > models.traffic["close"].value:
        flags.append("Traffic costs more at the larger gap")
    check("Overtaking slope", "overtake_slope", models.overtaking.slope_per_s)
    for year, season in models.pace.items():
        for (driver, team), gap in season.gap_pct.items():
            check(f"{year} {driver} ({team}) pace gap", "driver_gap_pct", gap)
    return flags


def to_json(value: Any) -> Any:  # noqa: ANN401
    """Plain JSON data from nested dataclasses and dictionaries."""
    if isinstance(value, Estimate):
        return value.as_json()
    if is_dataclass(value):
        return {f.name: to_json(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, dict):
        return {str(k): to_json(v) for k, v in value.items()}
    return value


def parameters(models: Models, config: ModelConfig) -> dict[str, Any]:
    """The contents of the parameter file."""

    def observed(table: Any, n: int, note: str) -> dict[str, Any]:  # noqa: ANN401
        return {"values": table, "n": n, "source": "pooled", "uncertainty": None, "note": note}

    pit = models.pit
    lap_1 = {
        zone: observed(counts, sum(counts.values()), "observed counts of places gained")
        for zone, counts in models.lap_1.items()
    }
    cautions = {}
    for status, model in models.cautions.items():
        cautions[status] = {
            "lap_1_chance": to_json(model.lap_1_chance),
            "chance_per_lap": to_json(model.chance_per_lap),
            "mean_laps": to_json(model.mean_laps),
            "laps_quantiles": observed(model.laps_quantiles, model.mean_laps.n, "periods"),
            "seconds_quantiles": observed(model.seconds_quantiles, model.mean_laps.n, "periods"),
            "lap_time_ratio": to_json(model.lap_time_ratio),
            "pit_loss_ratio": to_json(pit.caution_ratio[status]),
        }
    return {
        "version": VERSION,
        "source": "OpenF1 (openf1.org), CC BY-NC-SA 4.0; fitted values are derived from it",
        "training_years": config.training_years,
        "training_races": models.training.races.height,
        "fuel": {
            "s_per_kg": to_json(Estimate(config.fuel.s_per_kg, None, 0, "assumed")),
            "start_kg": to_json(Estimate(config.fuel.start_kg, None, 0, "assumed")),
        },
        "tracks": {
            track: {
                "base_lap_s": to_json(models.base_s[track]),
                "tyres": to_json(models.tyres[track]),
                "pit_loss_s": to_json(pit.green_loss_s[track]),
                "pit_entry_fraction": to_json(pit.entry_fraction[track]),
                "overtaking_intercept": to_json(models.overtaking.track_intercept[track]),
                "caution_multiplier": {
                    s: to_json(m.track_multiplier[track]) for s, m in models.cautions.items()
                },
            }
            for track in config.tracks
        },
        "pace": {
            str(year): {
                "race_day_sd_pct": to_json(season.race_day_sd_pct),
                "entries": [
                    {"driver": d, "team": t, "gap_pct": to_json(e)}
                    for (d, t), e in season.gap_pct.items()
                ],
            }
            for year, season in models.pace.items()
        },
        "race_wear_spread": to_json(models.race_wear_spread),
        "traffic_s": to_json(models.traffic),
        "variation": {
            **to_json(models.variation),
            "shape_quantiles": observed(
                models.variation.shape_quantiles,
                models.variation.typical_spread_pct.n,
                "ordinary laps, in units of the driver's spread",
            ),
        },
        "start": {
            "lap_1_extra_s": to_json(models.start[0]),
            "spacing_after_lap_1_s": to_json(models.start[1]),
        },
        "pit_stops": {
            "stationary_s": to_json(pit.stationary_s),
            "stationary_quantiles_s": observed(
                pit.stationary_quantiles_s, pit.stationary_s.n, "normal stops"
            ),
            "slow_stop_chance": to_json(pit.slow_stop_chance),
            "slow_stop_quantiles_s": observed(
                pit.slow_stop_quantiles_s,
                round(pit.slow_stop_chance.value * pit.slow_stop_chance.n),
                "slow stops",
            ),
        },
        "overtaking_slope_per_s": to_json(models.overtaking.slope_per_s),
        "overtaking_gap_slope_per_s": to_json(models.overtaking.gap_slope_per_s),
        "cautions": cautions,
        "retirements": to_json(models.retirements),
        "lap_1_places_gained": lap_1,
        "flags": plausibility_flags(models, config),
    }
