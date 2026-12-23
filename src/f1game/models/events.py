"""Race events: pit stops, overtaking, safety cars, retirements and lap 1 (SPEC 5.2)."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise

import numpy as np
import polars as pl
from scipy.stats import nbinom

from f1game.models.config import ModelConfig
from f1game.models.data import RaceData
from f1game.models.estimate import (
    Array,
    Estimate,
    median_estimate,
    pool,
)
from f1game.models.laptime import LapFit

CAUTIONS = ("safety_car", "vsc")
QUANTILES = (0.05, 0.25, 0.5, 0.75, 0.95)


def _bootstrap_error(values: list[float], groups: list[int]) -> float:
    """Standard error of a median when values from one race are related."""
    by_group: dict[int, list[float]] = defaultdict(list)
    for v, g in zip(values, groups, strict=True):
        by_group[g].append(v)
    pools = list(by_group.values())
    rng = np.random.default_rng(0)
    medians = [
        np.median(np.concatenate([pools[i] for i in rng.integers(len(pools), size=len(pools))]))
        for _ in range(500)
    ]
    return float(np.std(medians))


# --- Pit stops -------------------------------------------------------------------------------


@dataclass(frozen=True)
class PitModel:
    green_loss_s: dict[str, Estimate]
    """Track: time lost by a green-flag stop, including a typical stationary time."""
    caution_ratio: dict[str, Estimate]
    """Status: loss as a share of the green-flag loss."""
    stationary_s: Estimate
    stationary_quantiles_s: dict[str, float]
    slow_stop_chance: Estimate
    slow_stop_quantiles_s: dict[str, float]
    entry_fraction: dict[str, Estimate]
    """Track: how far round the lap the pit lane begins, as a share of lap time."""


def _lap_pairs(laps: pl.DataFrame) -> pl.DataFrame:
    """Each lap joined with the same car's next lap, whose columns end in `_next`."""
    following = laps.with_columns(lap=pl.col("lap") - 1)
    return laps.join(
        following, on=["session_key", "driver_number", "lap"], how="inner", suffix="_next"
    )


def green_pit_losses(laps: pl.DataFrame, races: dict[int, LapFit]) -> pl.DataFrame:
    """In-lap plus out-lap, less what the same car would have done on a clear track."""
    expected = pl.concat(
        [
            race.with_columns(expected_s=pl.Series(races[int(key)].predict(race)))
            for (key,), race in laps.group_by(["session_key"], maintain_order=True)
        ]
    )
    return (
        _lap_pairs(expected)
        .filter((pl.col("exclusions") == ["in_lap"]) & (pl.col("exclusions_next") == ["out_lap"]))
        .with_columns(
            loss_s=pl.col("lap_time_s")
            + pl.col("lap_time_s_next")
            - pl.col("expected_s")
            - pl.col("expected_s_next")
        )
        .filter(pl.col("loss_s").is_finite())
    )


def caution_pit_losses(laps: pl.DataFrame, status: str) -> pl.DataFrame:
    """Stops under a safety car or VSC, against cars that stayed out on the same two laps."""
    both = _lap_pairs(laps).filter(
        pl.col("track_status").list.contains(status)
        & pl.col("track_status_next").list.contains(status)
        & ~pl.col("track_status").list.contains("red_flag")
        & ~pl.col("track_status_next").list.contains("red_flag")
        & (pl.col("lap") > 1)
    )
    both = both.with_columns(two_laps=pl.col("lap_time_s") + pl.col("lap_time_s_next")).filter(
        pl.col("two_laps").is_not_null()
    )

    def has(reason: str, suffix: str = "") -> pl.Expr:
        return pl.col("exclusions" + suffix).list.contains(reason)

    stayed_out = (
        both.filter(
            ~has("in_lap") & ~has("out_lap") & ~has("in_lap", "_next") & ~has("out_lap", "_next")
        )
        .group_by("session_key", "lap")
        .agg(normal=pl.col("two_laps").median(), others=pl.len())
        .filter(pl.col("others") >= 3)
    )
    return (
        both.filter(has("in_lap") & ~has("out_lap") & ~has("in_lap", "_next"))
        .join(stayed_out, on=["session_key", "lap"])
        .with_columns(loss_s=pl.col("two_laps") - pl.col("normal"))
        .sort("session_key", "driver_number", "lap")  # joins do not keep an order
    )


def fit_pit(
    training: RaceData, timed: RaceData, races: dict[int, LapFit], config: ModelConfig
) -> PitModel:
    """`training` sets the losses; `timed` may also hold later races, for stationary times."""
    green = green_pit_losses(training.laps, races)
    losses = {}
    for (circuit,), rows in green.group_by(["circuit"], maintain_order=True):
        value, error = median_estimate(rows["loss_s"].to_list())
        seasons = [
            float(np.median(r["loss_s"].to_numpy()))
            for _, r in rows.group_by(["session_key"], maintain_order=True)
        ]
        if len(seasons) > 1:
            error = max(error, float(np.std(seasons, ddof=1)) / len(seasons) ** 0.5)
        losses[str(circuit)] = Estimate(value, error, rows.height, "fitted", "green-flag stops")

    ratios = {}
    for status in CAUTIONS:
        rows = caution_pit_losses(training.laps, status)
        rows = rows.filter(pl.col("circuit").is_in(list(losses)))
        shares = [
            loss / losses[c].value for loss, c in rows.select("loss_s", "circuit").iter_rows()
        ]
        ratios[status] = Estimate(
            float(np.median(shares)),
            _bootstrap_error(shares, rows["session_key"].to_list()),
            len(shares),
            "pooled",
            f"stops in {rows['session_key'].n_unique()} races at all tracks",
        )

    # Penalties are served while stationary, and a car that never left was retiring.
    stops = timed.stops.filter(
        pl.col("stationary_s").is_not_null()
        & (pl.col("pending_penalty_s") == 0)
        & (pl.col("lane_s") < 60)
    )["stationary_s"].to_numpy()
    slow = stops >= config.slow_stop_s
    normal, normal_error = median_estimate(stops[~slow].tolist())
    chance = float(slow.mean())
    return PitModel(
        green_loss_s={t: losses[t] for t in config.tracks},
        caution_ratio=ratios,
        stationary_s=Estimate(
            normal, normal_error, int((~slow).sum()), "pooled", "median of normal stops"
        ),
        stationary_quantiles_s=_quantiles(stops[~slow]),
        slow_stop_chance=Estimate(
            chance, (chance * (1 - chance) / len(stops)) ** 0.5, len(stops), "pooled", "per stop"
        ),
        slow_stop_quantiles_s=_quantiles(stops[slow]),
        entry_fraction={t: fit_pit_entry(training, t) for t in config.tracks},
    )


def fit_pit_entry(data: RaceData, track: str) -> Estimate:
    """A car's lap ends partway down the pit lane. Time in the lane, less the time from the line to
    the exit, is how long before the line it came in."""
    following = data.laps.select(
        "session_key", "driver_number", lap=pl.col("lap") - 1, line_at="started_at"
    )
    stops = (
        data.stops.filter(
            (pl.col("circuit") == track)
            & (pl.col("track_status").list.len() == 0)
            & (pl.col("lane_s") < 60)
        )
        .join(following, on=["session_key", "driver_number", "lap"])
        .with_columns(
            before=pl.col("lane_s")
            - (pl.col("exited_at") - pl.col("line_at")).dt.total_milliseconds() / 1000
        )
        .drop_nulls("before")
    )
    typical = data.laps.filter((pl.col("circuit") == track) & pl.col("usable"))["lap_time_s"]
    lap = float(np.median(typical.to_numpy()))
    value, error = median_estimate(stops["before"].to_list())
    return Estimate(1 - value / lap, error / lap, stops.height, "fitted", "green-flag stops")


def _quantiles(values: Array) -> dict[str, float]:
    return {f"{q:g}": round(float(np.quantile(values, q)), 3) for q in QUANTILES}


# --- Overtaking ------------------------------------------------------------------------------


@dataclass(frozen=True)
class OvertakingModel:
    """Chance per lap = 1 / (1 + exp(-score)), where

    score = track + slope * pace advantage + gap slope * (distance behind - 1), all in seconds."""

    track_intercept: dict[str, Estimate]
    """At equal pace, one second behind."""
    slope_per_s: Estimate
    gap_slope_per_s: Estimate

    def chance(self, track: str, advantage_s: Array, gap_s: Array) -> Array:
        score = self.track_intercept[track].value + self.slope_per_s.value * advantage_s
        score = score + self.gap_slope_per_s.value * (gap_s - 1)
        return np.asarray(1 / (1 + np.exp(-score)), float)


def overtaking_chances(
    laps: pl.DataFrame, races: dict[int, LapFit], max_gap_s: float
) -> pl.DataFrame:
    """Pairs of cars on the same lap, nose to tail, and whether they swapped by its end."""
    rows = []
    for (key,), race in laps.group_by(["session_key"], maintain_order=True):
        expected = races[int(key)].predict(race)
        race = race.with_columns(expected_s=pl.Series(expected))
        cars = _lap_pairs(race).filter(
            pl.col("started_at").is_not_null() & pl.col("started_at_next").is_not_null()
        )
        # A slow lap by the car ahead is a real chance to pass, so outliers stay in.
        cars = cars.with_columns(
            racing=pl.col("exclusions").list.set_difference(["outlier"]).list.len() == 0
        )
        for _, field in cars.group_by(["lap"], maintain_order=True):
            order = field.sort("started_at").select(
                "circuit", "session_key", "started_at", "started_at_next", "expected_s", "racing"
            )
            listed = order.rows()
            for ahead, behind in pairwise(listed):
                gap = (behind[2] - ahead[2]).total_seconds()
                advantage = ahead[4] - behind[4]
                if ahead[5] and behind[5] and gap <= max_gap_s and np.isfinite(advantage):
                    rows.append((behind[0], behind[1], advantage, gap, behind[3] < ahead[3]))
    schema = {
        "circuit": pl.String(),
        "session_key": pl.Int64(),
        "advantage_s": pl.Float64(),
        "gap_s": pl.Float64(),
        "passed": pl.Boolean(),
    }
    return pl.DataFrame(rows, schema=schema, orient="row")


def logistic(x: Array, passed: Array, steps: int = 50) -> tuple[Array, Array]:
    """Logistic regression by Newton's method, with a trace of ridge so it always converges."""
    beta = np.zeros(x.shape[1])
    ridge = 1e-3 * np.eye(x.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-x @ beta))
        hessian = (x * (p * (1 - p))[:, None]).T @ x + ridge
        step = np.linalg.solve(hessian, x.T @ (passed - p) - ridge @ beta)
        beta = beta + step
        if np.abs(step).max() < 1e-8:
            break
    return beta, np.linalg.inv(hessian)


def fit_overtaking(pairs: pl.DataFrame, config: ModelConfig) -> OvertakingModel:
    circuits = pairs["circuit"].unique().sort().to_list()
    x = np.zeros((pairs.height, len(circuits) + 2))
    x[np.arange(pairs.height), [circuits.index(c) for c in pairs["circuit"]]] = 1
    x[:, -2] = pairs["advantage_s"].to_numpy()
    x[:, -1] = pairs["gap_s"].to_numpy() - 1
    beta, covariance = logistic(x, pairs["passed"].to_numpy().astype(float))
    error = np.sqrt(np.diag(covariance))
    pooled = pool(beta[:-2].tolist(), error[:-2].tolist())
    intercepts = {}
    for track in config.tracks:
        i = circuits.index(track)
        n = pairs.filter(pl.col("circuit") == track).height
        value, se = pooled.combine(float(beta[i]), float(error[i]))
        intercepts[track] = Estimate(
            value, se, n, "fitted", "nose-to-tail laps; shrunk towards all tracks"
        )
    return OvertakingModel(
        intercepts,
        Estimate(float(beta[-2]), float(error[-2]), pairs.height, "pooled", "nose-to-tail laps"),
        Estimate(float(beta[-1]), float(error[-1]), pairs.height, "pooled", "nose-to-tail laps"),
    )


# --- Safety cars and retirements ----------------------------------------------------------------


@dataclass(frozen=True)
class CautionModel:
    lap_1_chance: Estimate
    chance_per_lap: Estimate
    """After lap 1."""
    track_multiplier: dict[str, Estimate]
    laps_quantiles: dict[str, float]
    mean_laps: Estimate
    seconds_quantiles: dict[str, float]
    lap_time_ratio: Estimate


def fit_caution(data: RaceData, status: str, config: ModelConfig) -> CautionModel:
    leaders = data.results.filter(pl.col("finish") == 1).select("session_key", "driver_number")
    leader_laps = data.laps.join(leaders, on=["session_key", "driver_number"]).with_columns(
        ends_at=pl.col("started_at").shift(-1).over("session_key", order_by="lap")
    )
    starts = data.status.filter(pl.col("status") == status)
    on_lap_1: dict[str, int] = defaultdict(int)
    later: dict[str, int] = defaultdict(int)
    lengths = []
    for key, circuit, start, end in starts.select(
        "session_key", "circuit", "started_at", "ended_at"
    ).iter_rows():
        laps = leader_laps.filter(pl.col("session_key") == key)
        touched = laps.filter(
            (pl.col("started_at") < end)
            & (pl.col("ends_at").is_null() | (pl.col("ends_at") > start))
        )
        if touched.is_empty():
            continue
        (on_lap_1 if touched["lap"].min() == 1 else later)[circuit] += 1
        lengths.append(touched.height)

    races = data.races.height
    distance: dict[str, int] = dict(
        data.races.group_by("circuit").agg(pl.col("race_laps").sum() - pl.len()).iter_rows()
    )
    total_laps, total = sum(distance.values()), sum(later.values())
    rate = total / total_laps
    prior = _gamma_prior([later[c] for c in distance], [rate * n for n in distance.values()])
    multipliers = {}
    for track in config.tracks:
        expected = rate * distance[track]
        value = (later[track] + prior) / (expected + prior)
        multipliers[track] = Estimate(
            value,
            (later[track] + prior) ** 0.5 / (expected + prior),
            data.races.filter(pl.col("circuit") == track).height,
            "pooled",
            f"races, with {later[track]} seen; shrunk towards all tracks",
        )
    first = sum(on_lap_1.values()) / races
    ratios = _caution_lap_ratios(data, status)
    value, error = median_estimate(ratios)
    return CautionModel(
        lap_1_chance=Estimate(
            first, (first * (1 - first) / races) ** 0.5, races, "pooled", "races"
        ),
        chance_per_lap=Estimate(
            rate, total**0.5 / total_laps, total_laps, "pooled", f"race laps, {total} seen"
        ),
        track_multiplier=multipliers,
        laps_quantiles=_quantiles(np.array(lengths, float)),
        mean_laps=Estimate(
            float(np.mean(lengths)),
            float(np.std(lengths, ddof=1)) / len(lengths) ** 0.5,
            len(lengths),
            "pooled",
            "periods, counting part laps by the leader",
        ),
        seconds_quantiles=_quantiles(
            starts.select(s=(pl.col("ended_at") - pl.col("started_at")).dt.total_seconds())["s"]
            .cast(pl.Float64)
            .to_numpy()
        ),
        lap_time_ratio=Estimate(
            value, error, len(ratios), "pooled", "full laps, against a typical clean lap"
        ),
    )


def _gamma_prior(seen: list[int], expected: list[float]) -> float:
    """How strongly to pull a track's rate towards average: the strength that best fits the data."""
    strengths = np.geomspace(0.5, 50, 40)
    k, e = np.array(seen), np.array(expected)
    scores = [nbinom.logpmf(k, a, a / (a + e)).sum() for a in strengths]
    return float(strengths[int(np.argmax(scores))])


def _caution_lap_ratios(data: RaceData, status: str) -> list[float]:
    typical = (
        data.laps.filter("usable").group_by("session_key").agg(m=pl.col("lap_time_s").median())
    )
    periods: dict[int, list[tuple[datetime, datetime]]] = defaultdict(list)
    for key, start, end in (
        data.status.filter(pl.col("status") == status)
        .select("session_key", "started_at", "ended_at")
        .iter_rows()
    ):
        periods[key].append((start, end))
    laps = (
        data.laps.filter(
            pl.col("track_status").list.contains(status)
            & ~pl.col("track_status").list.contains("red_flag")
            & (pl.col("lap") > 1)
            & ~pl.col("exclusions").list.contains("in_lap")
            & ~pl.col("exclusions").list.contains("out_lap")
            & pl.col("lap_time_s").is_not_null()
            & pl.col("started_at").is_not_null()
        )
        .join(typical, on="session_key")
        .with_columns(
            end=pl.col("started_at") + pl.duration(milliseconds=pl.col("lap_time_s") * 1e3)
        )
    )
    ratios = []
    for key, start, end, time, m in laps.select(
        "session_key", "started_at", "end", "lap_time_s", "m"
    ).iter_rows():
        covered = sum(
            max(0.0, (min(end, b) - max(start, a)).total_seconds()) for a, b in periods[key]
        )
        if covered >= 0.9 * time:
            ratios.append(time / m)
    return ratios


@dataclass(frozen=True)
class RetirementModel:
    lap_1_chance: Estimate
    chance_per_lap: Estimate


def fit_retirements(data: RaceData) -> RetirementModel:
    starters = data.results.filter(~pl.col("dns"))
    laps = starters["laps"].fill_null(0)
    first = int((starters["dnf"] & (laps == 0)).sum())
    later = int((starters["dnf"] & (laps > 0)).sum())
    exposure = int((laps - 1).clip(0).sum())
    share = first / starters.height
    return RetirementModel(
        Estimate(
            share,
            (share * (1 - share) / starters.height) ** 0.5,
            starters.height,
            "pooled",
            f"starters, {first} retired",
        ),
        Estimate(
            later / exposure,
            later**0.5 / exposure,
            exposure,
            "pooled",
            f"car laps, {later} retired",
        ),
    )


def fit_lap_1(data: RaceData) -> dict[str, dict[str, int]]:
    """Places gained on lap 1 (negative is lost), counted by part of the grid."""
    first = data.laps.filter(
        (pl.col("lap") == 1)
        & pl.col("position").is_not_null()
        & ~pl.col("exclusions").list.contains("in_lap")
    )
    moves = first.join(
        data.results.select("session_key", "driver_number", "start_position"),
        on=["session_key", "driver_number"],
    ).drop_nulls("start_position")
    result = {}
    for name, low, high in (("1-5", 1, 5), ("6-10", 6, 10), ("11-15", 11, 15), ("16-20", 16, 20)):
        gained = moves.filter(pl.col("start_position").is_between(low, high)).select(
            gained=pl.col("start_position") - pl.col("position")
        )["gained"]
        counts = gained.value_counts().sort("gained")
        result[name] = {str(k): int(n) for k, n in counts.iter_rows()}
    return result


def fit_start(data: RaceData, races: dict[int, LapFit]) -> tuple[Estimate, Estimate]:
    """Extra time the leader's first lap takes, and the usual spacing between cars after it."""
    clean = data.laps.filter(
        (pl.col("lap") == 1)
        & pl.col("lap_time_s").is_not_null()
        & (pl.col("position") == 1)
        & pl.col("exclusions")
        .list.set_intersection(["safety_car", "red_flag", "vsc"])
        .list.len()
        .eq(0)
    )
    extra = [
        time - expected
        for (key,), race in clean.group_by(["session_key"], maintain_order=True)
        for time, expected in zip(race["lap_time_s"], races[int(key)].predict(race), strict=True)
        if np.isfinite(expected)
    ]
    second = (
        data.laps.filter((pl.col("lap") == 2) & pl.col("started_at").is_not_null())
        .join(clean.select("session_key"), on="session_key", how="semi")
        .sort("session_key", "started_at")
        .with_columns(
            gap=pl.col("started_at").diff().over("session_key").dt.total_milliseconds() / 1000
        )["gap"]
        .drop_nulls()
        .to_list()
    )
    value, error = median_estimate(extra)
    spacing, spacing_error = median_estimate(second)
    return (
        Estimate(value, error, len(extra), "pooled", "races, leader's first lap"),
        Estimate(spacing, spacing_error, len(second), "pooled", "gaps after lap 1"),
    )
