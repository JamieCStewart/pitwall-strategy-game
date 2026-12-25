"""Lap time model: tyres, traffic, car and driver pace, and random variation (SPEC 5.1).

Everything rests on one regression: fuel-corrected lap time against a level for each car in each
race, plus an offset and a wear rate for each compound, plus time lost behind other cars.
"""

from collections import defaultdict
from dataclasses import dataclass, replace

import numpy as np
import polars as pl

from f1game.models.config import ModelConfig
from f1game.models.data import forced_visits
from f1game.models.estimate import (
    Array,
    Estimate,
    Pooled,
    assumed,
    least_squares,
    median_estimate,
    pool,
    robust_spread,
)

COMPOUNDS = ("SOFT", "MEDIUM", "HARD")
REFERENCE = "MEDIUM"
Car = tuple[int, int]
"""Race session key and driver number."""


def fuel_effect(laps: pl.DataFrame, s_per_kg: float, start_kg: float) -> Array:
    """Seconds added by fuel on board at the start of each lap, burned evenly to zero."""
    burned = (laps["lap"].to_numpy() - 1) / laps["race_laps"].to_numpy()
    return np.asarray(s_per_kg * start_kg * (1 - burned), float)


@dataclass(frozen=True)
class LapFit:
    level: dict[Car, float]
    """Lap time of each car on the reference tyre, new, with an empty tank and clear track."""
    offset: dict[str, tuple[float, float]]
    """Compound: seconds against the reference tyre, and standard error."""
    wear: dict[str, tuple[float, float]]
    """Compound: seconds per lap of age, and standard error."""
    traffic: tuple[tuple[float, float], tuple[float, float]] | None
    laps: dict[str, int]
    fuel_s_per_kg: float
    fuel_kg: float

    def predict(self, laps: pl.DataFrame) -> Array:
        """Expected clear-track lap times. NaN where the car or compound was not fitted."""
        nan = (float("nan"), 0.0)
        compounds = laps["compound"].to_list()
        cars = zip(laps["session_key"], laps["driver_number"], strict=True)
        level = np.array([self.level.get(car, float("nan")) for car in cars])
        offset = np.array([self.offset.get(c, nan)[0] for c in compounds])
        wear = np.array([self.wear.get(c, nan)[0] for c in compounds])
        age = laps["tyre_age"].cast(pl.Float64).fill_null(float("nan")).to_numpy()
        fuel = fuel_effect(laps, self.fuel_s_per_kg, self.fuel_kg)
        return np.asarray(level + offset + wear * age + fuel, float)


def fit_laps(
    laps: pl.DataFrame,
    config: ModelConfig,
    *,
    min_compound_laps: int,
    traffic: bool,
    s_per_kg: float | None = None,
) -> LapFit:
    """Fit usable laps from one or more races at one track."""
    rate = config.fuel.s_per_kg if s_per_kg is None else s_per_kg
    counts = {c: laps.filter(pl.col("compound") == c).height for c in COMPOUNDS}
    compounds = [c for c in COMPOUNDS if counts[c] >= min_compound_laps]
    laps = laps.filter(pl.col("compound").is_in(compounds) & pl.col("tyre_age").is_not_null())
    # Without mediums the levels refer to another tyre, which pace comparisons can still use.
    reference = REFERENCE if REFERENCE in compounds else (compounds or [REFERENCE])[-1]
    others = [c for c in compounds if c != reference]

    cars: list[Car] = list(zip(laps["session_key"], laps["driver_number"], strict=True))
    car_index = {car: i for i, car in enumerate(dict.fromkeys(cars))}
    compound = laps["compound"].to_numpy()
    age = laps["tyre_age"].to_numpy().astype(float)
    levels = np.zeros((len(laps), len(car_index)))
    levels[np.arange(len(laps)), [car_index[c] for c in cars]] = 1
    columns = [levels]
    columns += [(compound == c).astype(float)[:, None] for c in others]
    columns += [((compound == c) * age)[:, None] for c in compounds]
    if traffic:
        gap = laps["gap_s"].fill_null(float("inf")).to_numpy()
        close, near = config.traffic.close_gap_s, config.traffic.near_gap_s
        columns += [(gap <= close).astype(float)[:, None]]
        columns += [((gap > close) & (gap <= near)).astype(float)[:, None]]
    y = laps["lap_time_s"].to_numpy() - fuel_effect(laps, rate, config.fuel.start_kg)
    stints = list(zip(laps["session_key"], laps["driver_number"], laps["stint"], strict=True))
    beta, covariance = least_squares(np.hstack(columns), y, stints)
    error = np.sqrt(np.diag(covariance).clip(0))

    at = len(car_index)
    offset = {reference: (0.0, 0.0)}
    for c in others:
        offset[c] = (float(beta[at]), float(error[at]))
        at += 1
    wear = {}
    for c in compounds:
        wear[c] = (float(beta[at]), float(error[at]))
        at += 1
    return LapFit(
        level={car: float(beta[i]) for car, i in car_index.items()},
        offset=offset,
        wear=wear,
        traffic=(
            (float(beta[at]), float(error[at])),
            (float(beta[at + 1]), float(error[at + 1])),
        )
        if traffic
        else None,
        laps={c: counts[c] for c in compounds},
        fuel_s_per_kg=rate,
        fuel_kg=config.fuel.start_kg,
    )


def fit_each_race(laps: pl.DataFrame, config: ModelConfig) -> dict[int, LapFit]:
    """One fit per race on all usable laps, traffic included."""
    return {
        int(key): fit_laps(race, config, min_compound_laps=20, traffic=True)
        for (key,), race in laps.filter("usable").group_by(["session_key"], maintain_order=True)
    }


# --- Tyres -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class TyreModel:
    offset_s: Estimate
    wear_s_per_lap: Estimate
    cliff_age: Estimate
    cliff_s_per_lap: Estimate


def fit_tyres(
    laps: pl.DataFrame, config: ModelConfig, s_per_kg: float | None = None
) -> tuple[dict[str, LapFit], dict[str, dict[str, TyreModel]]]:
    """Clean-air fits for every track, and tyre models for the chosen ones."""
    clean = laps.filter(pl.col("usable") & pl.col("clean_air"))

    def fit(rows: pl.DataFrame) -> LapFit:
        return fit_laps(
            rows,
            config,
            min_compound_laps=config.tyres.min_laps_to_fit,
            traffic=False,
            s_per_kg=s_per_kg,
        )

    fits = {
        str(circuit): fit(rows)
        for (circuit,), rows in clean.group_by(["circuit"], maintain_order=True)
    }
    typical = {
        str(circuit): float(np.median(rows["lap_time_s"].to_numpy()))
        for (circuit,), rows in clean.group_by(["circuit"], maintain_order=True)
    }
    models: dict[str, dict[str, TyreModel]] = {}
    for track in config.tracks:
        rows = clean.filter(pl.col("circuit") == track)
        # Two races can disagree by more than either one's own uncertainty shows.
        seasons = [fit(season) for _, season in rows.group_by(["session_key"], maintain_order=True)]
        models[track] = {
            c: TyreModel(
                offset_s=_tyre_estimate("offset", c, track, fits, seasons, typical, rows, config),
                wear_s_per_lap=_tyre_estimate(
                    "wear", c, track, fits, seasons, typical, rows, config
                ),
                cliff_age=cliff_age(laps, c, track, config),
                cliff_s_per_lap=assumed(
                    config.tyres.cliff_s_per_lap, "extra seconds per lap beyond the cliff age"
                ),
            )
            for c in COMPOUNDS
        }
        soft, medium = models[track]["SOFT"], models[track][REFERENCE]
        models[track]["SOFT"] = replace(
            soft, wear_s_per_lap=thin_soft_wear(soft.wear_s_per_lap, medium.wear_s_per_lap, config)
        )
    return fits, models


def _tyre_estimate(
    kind: str,
    compound: str,
    track: str,
    fits: dict[str, LapFit],
    seasons: list[LapFit],
    typical: dict[str, float],
    rows: pl.DataFrame,
    config: ModelConfig,
) -> Estimate:
    n = rows.filter(pl.col("compound") == compound).height
    if kind == "offset" and compound == REFERENCE:
        return Estimate(0.0, 0.0, n, "fitted", "reference tyre")
    own: tuple[float, float] | None = getattr(fits[track], kind).get(compound)
    if own is not None:
        by_season = [v[0] for f in seasons if (v := getattr(f, kind).get(compound)) is not None]
        if len(by_season) > 1:
            between = float(np.std(by_season, ddof=1) / len(by_season) ** 0.5)
            own = (own[0], max(own[1], between))
        if n >= config.tyres.min_laps:
            return Estimate(*own, n, "fitted", "clean-air laps")
    # Tracks differ in length, so other tracks are compared as a share of the lap time.
    elsewhere = [
        (v[0] / typical[t], v[1] / typical[t])
        for t, f in fits.items()
        if t != track
        and REFERENCE in f.laps
        and f.laps.get(compound, 0) >= config.tyres.min_laps
        and (v := getattr(f, kind).get(compound)) is not None
    ]
    if not elsewhere:
        raise ValueError(f"no track has enough {compound} laps to pool")
    pooled = pool([v for v, _ in elsewhere], [e for _, e in elsewhere])
    scale = typical[track]
    if own is None:
        value, error = pooled.mean, pooled.new_group_se
    else:
        value, error = pooled.combine(own[0] / scale, own[1] / scale)
    note = f"{n} own clean-air laps, combined with {pooled.n} other tracks"
    return Estimate(value * scale, error * scale, n, "pooled", note)


def thin_soft_wear(soft: Estimate, medium: Estimate, config: ModelConfig) -> Estimate:
    """Teams avoid softs where they wear badly, which leaves few laps to show it. Unless a track has
    enough of its own, softs there are assumed to wear faster than both the medium and the wear
    borrowed from tracks where teams did use them."""
    if soft.source == "fitted":
        return soft
    ratio, higher = config.tyres.thin_soft_wear_ratio, max(soft.value, medium.value)
    note = (
        f"{ratio:g} times the higher of the medium's wear ({medium.value:.3f}) and the pooled"
        f" estimate ({soft.value:.3f}, from {soft.note})"
    )
    return Estimate(ratio * higher, None, soft.n, "assumed", note)


def cliff_age(laps: pl.DataFrame, compound: str, track: str, config: ModelConfig) -> Estimate:
    """Just before the longest stints anyone did on this tyre at this track."""
    # A stint cut short by a forced visit says nothing about how long the tyre lasts.
    cut = laps.join(forced_visits(laps), on=["session_key", "driver_number", "lap"], how="semi")
    stints = (
        laps.join(cut, on=["session_key", "driver_number", "stint"], how="anti")
        .group_by("circuit", "compound", "session_key", "driver_number", "stint")
        .agg(pl.col("tyre_age").max())
        .drop_nulls("tyre_age")
    )
    longest, enough = config.tyres.cliff_longest_stints, config.tyres.cliff_min_stints
    before = config.tyres.cliff_share_of_longest
    ages = {
        (str(circuit), str(c)): before
        * float(np.median(np.sort(rows["tyre_age"].to_numpy())[-longest:]))
        for (circuit, c), rows in stints.group_by(["circuit", "compound"])
        if rows.height >= enough
    }
    if (track, compound) in ages:
        note = f"{before:g} of the median of the {longest} longest stints at this track"
        return assumed(ages[track, compound], note)
    # Where few cars used a tyre, even its longest stint was probably cut short by choice.
    shares = [
        age / ages[t, REFERENCE]
        for (t, c), age in ages.items()
        if c == compound and (t, REFERENCE) in ages
    ]
    if (track, REFERENCE) not in ages or not shares:
        raise ValueError(f"too few stints to place the {compound} cliff at {track}")
    share = float(np.median(shares))
    note = f"{share:.2f} of the medium's, the median of {len(shares)} tracks with enough stints"
    return assumed(share * ages[track, REFERENCE], note)


def fit_traffic(races: dict[int, LapFit], n: int) -> dict[str, Estimate]:
    """Seconds lost per lap behind another car, averaged over races."""
    result = {}
    for i, name in enumerate(("close", "near")):
        found = [f.traffic[i] for f in races.values() if f.traffic and f.traffic[i][1] > 0]
        pooled = pool([v for v, _ in found], [e for _, e in found])
        result[name] = Estimate(
            pooled.mean, pooled.mean_se, n, "pooled", f"laps, across {pooled.n} races"
        )
    return result


# --- Car and driver pace ---------------------------------------------------------------------


@dataclass(frozen=True)
class SeasonPace:
    gap_pct: dict[tuple[str, str], Estimate]
    """(Driver, team): percentage gap to the fastest."""
    race_day_sd_pct: Estimate
    """How much a car's pace moves from race to race."""


def fit_pace(
    races: dict[int, LapFit], laps: pl.DataFrame, config: ModelConfig
) -> dict[int, SeasonPace]:
    usable = laps.filter("usable")
    counted = usable.group_by("session_key", "driver_number", "driver", "team", "year").len()
    seasons: dict[int, list[tuple[int, tuple[str, str], float]]] = defaultdict(list)
    for key, number, driver, team, year, n in counted.sort(
        "session_key", "driver_number"
    ).iter_rows():
        level = races[key].level.get((key, number))
        if n >= config.pace.min_laps and level is not None:
            seasons[year].append((key, (driver, team), 100 * float(np.log(level))))
    return {year: _season_pace(rows, config) for year, rows in sorted(seasons.items())}


def _season_pace(rows: list[tuple[int, tuple[str, str], float]], config: ModelConfig) -> SeasonPace:
    """Separate how quick each race was from how quick each driver was, then shrink."""
    race_index = {k: i for i, k in enumerate(dict.fromkeys(r[0] for r in rows))}
    entry_index = {e: i for i, e in enumerate(dict.fromkeys(r[1] for r in rows))}
    x = np.zeros((len(rows), len(race_index) + len(entry_index)))
    for i, (key, entry, _) in enumerate(rows):
        x[i, race_index[key]] = 1
        x[i, len(race_index) + entry_index[entry]] = 1
    y = np.array([r[2] for r in rows])
    beta, *_ = np.linalg.lstsq(x, y, rcond=None)
    residual = y - x @ beta
    freedom = len(rows) - len(race_index) - len(entry_index) + 1
    race_day = float((residual**2).sum() / freedom) ** 0.5
    pace = {e: float(beta[len(race_index) + i]) for e, i in entry_index.items()}
    n = {e: sum(r[1] == e for r in rows) for e in entry_index}

    teams: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for entry in entry_index:
        teams[entry[1]].append(entry)
    team_mean = {
        t: sum(n[e] * pace[e] for e in es) / sum(n[e] for e in es) for t, es in teams.items()
    }
    # Spread between team-mates, beyond what race-to-race noise explains.
    noise = {e: race_day**2 / n[e] for e in entry_index}
    team_mates = len(entry_index) - len(teams)
    apart = sum((pace[e] - team_mean[e[1]]) ** 2 for e in entry_index) / max(team_mates, 1)
    between = max(0.0, apart - float(np.mean(list(noise.values()))))
    shrunk = {}
    for e in entry_index:
        weight = between / (between + noise[e]) if between else 0.0
        team_error = race_day**2 / sum(n[o] for o in teams[e[1]])
        value = weight * pace[e] + (1 - weight) * team_mean[e[1]]
        shrunk[e] = (value, (weight * noise[e] + (1 - weight) ** 2 * team_error) ** 0.5)
    fastest = min(v for v, _ in shrunk.values())
    return SeasonPace(
        gap_pct={
            e: Estimate(
                v - fastest,
                error,
                n[e],
                "fitted" if n[e] >= config.pace.min_races else "pooled",
                "races; shrunk towards the team average",
            )
            for e, (v, error) in sorted(shrunk.items(), key=lambda item: item[1][0])
        },
        race_day_sd_pct=Estimate(
            race_day, race_day / (2 * freedom) ** 0.5, len(rows), "fitted", "car-races"
        ),
    )


def track_base(
    fit: LapFit,
    track: str,
    laps: pl.DataFrame,
    pace: dict[int, SeasonPace],
    config: ModelConfig,
) -> Estimate:
    """Lap time of the fastest car: new mediums, empty tank, clear track.

    Only the base year counts, as a track can change between seasons. Other years go in the note.
    """
    entries = (
        laps.filter(pl.col("circuit") == track)
        .select("session_key", "driver_number", "driver", "team", "year")
        .unique()
        .sort("session_key", "driver_number")
    )
    by_year: dict[int, list[float]] = defaultdict(list)
    for key, number, driver, team, year in entries.iter_rows():
        gap = pace[year].gap_pct.get((driver, team))
        level = fit.level.get((key, number))
        if gap is not None and level is not None:
            by_year[year].append(level * float(np.exp(-gap.value / 100)))
    base = by_year.pop(config.base_lap_year)
    value, error = median_estimate(base)
    others = ", ".join(f"{y}: {np.median(v):.2f}" for y, v in sorted(by_year.items()))
    note = f"cars in {config.base_lap_year}; excludes change between seasons"
    return Estimate(value, error, len(base), "fitted", note + (f" ({others})" if others else ""))


# --- Random variation ------------------------------------------------------------------------


@dataclass(frozen=True)
class Variation:
    driver_spread_pct: dict[str, Estimate]
    typical_spread_pct: Estimate
    slow_lap_chance: Estimate
    slow_lap_extra_pct: Estimate
    """Mean time lost on a slow lap, as a share of the lap time."""
    slow_lap_least_pct: Estimate
    shape_quantiles: dict[str, float]
    """Ordinary laps, in units of the driver's own spread."""


SHAPE = (0.005, 0.025, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.975, 0.995)


def residuals(races: dict[int, LapFit], laps: pl.DataFrame, config: ModelConfig) -> pl.DataFrame:
    """Percentage error on racing laps, including those set aside only for being slow."""
    racing = laps.filter(
        pl.col("usable")
        | ((pl.col("exclusions").list.len() == 1) & pl.col("exclusions").list.contains("outlier"))
    )
    parts = []
    for (key,), race in racing.group_by(["session_key"], maintain_order=True):
        fit = races[int(key)]
        expected = fit.predict(race)
        if fit.traffic:
            gap = race["gap_s"].fill_null(float("inf")).to_numpy()
            (close, _), (near, _) = fit.traffic
            limits = config.traffic
            behind = np.where(gap <= limits.near_gap_s, near, 0.0)
            expected = expected + np.where(gap <= limits.close_gap_s, close, behind)
        actual = race["lap_time_s"].to_numpy()
        parts.append(race.with_columns(residual_pct=pl.Series(100 * (actual / expected - 1))))
    return pl.concat(parts).filter(pl.col("residual_pct").is_finite())


def fit_variation(residual: pl.DataFrame, config: ModelConfig) -> Variation:
    values = residual["residual_pct"].to_numpy()
    typical = robust_spread(values)
    slow = values > config.slow_lap_scales * typical
    chance = float(slow.mean())
    extra = values[slow]
    own = {}
    for (driver,), rows in residual.group_by(["driver"], maintain_order=True):
        v = rows["residual_pct"].to_numpy()
        if len(v) >= 30:
            spread = robust_spread(v)
            # Neighbouring laps are alike, so count roughly one independent lap in three.
            own[str(driver)] = (spread, spread / (2 * len(v) / 3) ** 0.5, len(v))
    pooled: Pooled = pool([v[0] for v in own.values()], [v[1] for v in own.values()])
    return Variation(
        driver_spread_pct={
            d: Estimate(*pooled.combine(v, e), n, "fitted", "laps; shrunk towards all drivers")
            for d, (v, e, n) in sorted(own.items())
        },
        typical_spread_pct=Estimate(
            pooled.mean, pooled.new_group_se, len(values), "fitted", "laps; for drivers not listed"
        ),
        slow_lap_chance=Estimate(
            chance, (chance * (1 - chance) / len(values)) ** 0.5, len(values), "fitted", "per lap"
        ),
        slow_lap_extra_pct=Estimate(
            float(extra.mean()),
            float(extra.std() / len(extra) ** 0.5),
            len(extra),
            "fitted",
            "slow laps",
        ),
        slow_lap_least_pct=assumed(
            config.slow_lap_scales * typical, "where a lap starts to count as slow"
        ),
        shape_quantiles={
            f"{q:g}": round(float(np.quantile(values[~slow] / typical, q)), 4) for q in SHAPE
        },
    )
