"""Measure what drives strategy, in real or simulated races, with the same code for both.

Tyres, dirty air, overtaking and pit loss decide a strategy. A constant added to every lap time does
not, and none of these measures can see one.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
import polars as pl

from f1game.ai.simulate import History
from f1game.engine.params import COMPOUNDS, Floats, RaceParams
from f1game.ingest.clean import mark_outliers
from f1game.ingest.client import Row
from f1game.ingest.config import load_config
from f1game.ingest.schema import TABLES, build
from f1game.models.config import ModelConfig
from f1game.models.data import RaceData
from f1game.models.estimate import median_estimate
from f1game.models.events import caution_pit_losses, green_pit_losses, overtaking_chances
from f1game.models.laptime import fit_each_race, fit_laps, fit_traffic

START = datetime(2000, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Measure:
    value: float
    error: float
    n: int


@dataclass(frozen=True)
class StrategyFacts:
    wear: dict[tuple[str, str], Measure]
    """(track, compound): seconds per lap, per lap of age."""
    offset: dict[tuple[str, str], Measure]
    """(track, compound): seconds per lap against a medium, both new."""
    dirty_air: dict[str, Measure]
    pit_loss: dict[str, Measure]
    """Track: seconds lost by a green-flag stop."""
    caution_ratio: dict[str, Measure]
    """Status: seconds lost, as a share of the green-flag loss at the same track."""
    pairs: pl.DataFrame
    """Cars nose to tail, and whether they swapped."""


def measure(data: RaceData, config: ModelConfig) -> StrategyFacts:
    races = fit_each_race(data.laps, config)
    wear, offset, pit_loss = {}, {}, {}
    clean = data.laps.filter(pl.col("usable") & pl.col("clean_air"))
    losses = green_pit_losses(data.laps, races)
    for track in config.tracks:
        rows = clean.filter(pl.col("circuit") == track)
        if rows.height:
            fit = fit_laps(
                rows, config, min_compound_laps=config.tyres.min_laps_to_fit, traffic=False
            )
            for c, (value, error) in fit.wear.items():
                wear[track, c] = Measure(value, error, fit.laps[c])
            if "MEDIUM" in fit.laps:
                for c, (value, error) in fit.offset.items():
                    if c != "MEDIUM":
                        offset[track, c] = Measure(value, error, fit.laps[c])
        found = losses.filter(pl.col("circuit") == track)["loss_s"].to_list()
        if found:
            pit_loss[track] = Measure(*median_estimate(found), len(found))
    green_loss_s = {
        str(track): float(np.median(rows["loss_s"].to_numpy()))
        for (track,), rows in losses.group_by(["circuit"], maintain_order=True)
    }
    ratios = {}
    for status in ("safety_car", "vsc"):
        stops = caution_pit_losses(data.laps, status).filter(
            pl.col("circuit").is_in(list(green_loss_s))
        )
        shares = [v / green_loss_s[t] for v, t in stops.select("loss_s", "circuit").iter_rows()]
        if len(shares) > 1:
            ratios[status] = Measure(
                float(np.median(shares)),
                _race_error(shares, stops["session_key"].to_list()),
                len(shares),
            )
    traffic = fit_traffic(races, data.laps.height)
    return StrategyFacts(
        wear=wear,
        offset=offset,
        dirty_air={
            k: Measure(e.value, e.uncertainty or float("nan"), e.n) for k, e in traffic.items()
        },
        pit_loss=pit_loss,
        caution_ratio=ratios,
        pairs=overtaking_chances(data.laps, races, config.overtake_max_gap_s),
    )


def _race_error(values: list[float], races: list[int]) -> float:
    """Standard error of a median, by redrawing whole races."""
    pools = defaultdict(list)
    for value, race in zip(values, races, strict=True):
        pools[race].append(value)
    groups, rng = list(pools.values()), np.random.default_rng(0)
    medians = [
        np.median(np.concatenate([groups[i] for i in rng.integers(len(groups), size=len(groups))]))
        for _ in range(500)
    ]
    return float(np.std(medians))


def pass_chance(pairs: pl.DataFrame, params: dict[str, RaceParams]) -> Floats:
    """The model's chance of each pair swapping, for tracks in `params`."""
    chance = np.full(pairs.height, np.nan)
    advantage, gap = pairs["advantage_s"].to_numpy(), pairs["gap_s"].to_numpy()
    for track, p in params.items():
        here = (pairs["circuit"] == track).to_numpy()
        f = p.following
        score = f.pass_intercept + f.pass_slope * advantage + f.pass_gap_slope * (gap - 1)
        chance[here] = (1 / (1 + np.exp(-score)))[here]
    return chance


# --- Simulated races as clean tables ---------------------------------------------------------


def simulated_data(runs: list[tuple[str, RaceParams, History]], year: int, races: int) -> RaceData:
    """The first few races of each run, in the same form as cleaned real ones."""
    settings = load_config()[1]
    laps: list[Row] = []
    facts = []
    key = 0
    for track, params, history in runs:
        for r in range(min(races, len(history.line_at))):
            key += 1
            rows = _race_rows(key, params, history, r, settings.clean_air_gap_s)
            mark_outliers(rows, settings)
            for row in rows:
                row["usable"] = not row["exclusions"]
            laps += rows
            facts.append(
                {"session_key": key, "circuit": track, "year": year, "race_laps": params.laps}
            )
    race_table = pl.DataFrame(facts)
    table = build("laps", laps).join(race_table, on="session_key")
    table = table.with_columns(
        driver=pl.col("driver_number").cast(pl.String),
        team=pl.lit("simulated"),
        gap_s=pl.min_horizontal("gap_ahead_s", "line_gap_s"),
    ).sort("session_key", "driver_number", "lap")
    empty = {t: build(t, []) for t in TABLES}
    return RaceData(table, empty["pit_stops"], empty["results"], empty["track_status"], race_table)


def _race_rows(
    key: int, params: RaceParams, history: History, r: int, clean_air_gap_s: float
) -> list[Row]:
    ends = history.line_at[r]
    starts = np.hstack([np.zeros((len(ends), 1)), ends[:, :-1]])
    crossings = np.sort(ends[~np.isnan(ends)])
    rank = np.argsort(np.argsort(np.where(np.isnan(ends), np.inf, ends), axis=0), axis=0)
    # Gap to the car a place ahead, averaged over the two ends of the lap.
    ordered = np.sort(np.where(np.isnan(ends), np.inf, ends), axis=0)
    ahead = np.vstack([np.full((1, ends.shape[1]), np.nan), ordered[:-1]])
    end_gap = ends - np.take_along_axis(ahead, rank, axis=0)

    rows: list[Row] = []
    for car, lap in np.argwhere(~np.isnan(ends)).tolist():
        start, end = starts[car, lap], ends[car, lap]
        status = [s for k, s in enumerate(("safety_car", "vsc")) if history.under[r, car, lap, k]]
        gaps = [end_gap[car, i] for i in (lap - 1, lap) if i >= 0]
        gaps = [g for g in gaps if not np.isnan(g)]
        gap = float(np.mean(gaps)) if gaps else None
        line_gap = None
        if lap > 0:
            before = int(np.searchsorted(crossings, start))
            line_gap = float(start - crossings[before - 1]) if before else float("inf")
        reasons = {
            "lap_1": lap == 0,
            "in_lap": bool(history.pitted[r, car, lap]),
            "out_lap": lap > 0 and bool(history.pitted[r, car, lap - 1]),
        }
        near = [g for g in (gap, line_gap) if g is not None]
        rows.append(
            {
                "session_key": key,
                "driver_number": car + 1,
                "lap": lap + 1,
                "started_at": START + timedelta(days=key, seconds=float(start)),
                "lap_time_s": float(end - start),
                "sector_1_s": None,
                "sector_2_s": None,
                "sector_3_s": None,
                "stint": 1 + int(history.pitted[r, car, :lap].sum()),
                "compound": COMPOUNDS[history.compound[r, car, lap]],
                "tyre_age": int(history.tyre_age[r, car, lap]),
                "position": int(rank[car, lap]) + 1,
                "track_status": status,
                "gap_ahead_s": gap,
                "line_gap_s": line_gap,
                "clean_air": min(near, default=float("inf")) > clean_air_gap_s,
                "exclusions": [name for name, applies in reasons.items() if applies] + status,
                "usable": False,
            }
        )
    return rows
