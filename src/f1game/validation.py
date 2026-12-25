"""Compare simulated races with real ones (SPEC section 7).

    uv run python -m f1game.validation                  # 2024 races, for tuning
    uv run python -m f1game.validation --test           # 2025 at the first three tracks
    uv run python -m f1game.validation --final-test     # 2025 at the new tracks, run ONCE

How each check is measured was settled before the test races were run; see DECISIONS.md.
"""

import argparse
import os
import subprocess
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, fields, replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
from scipy.stats import rankdata

from f1game.ai.simulate import History, run
from f1game.ai.strategies import choose_rivals
from f1game.engine import classify
from f1game.engine.params import COMPOUNDS, Bools, Floats, Ints, RaceParams
from f1game.models.charts import NAMES
from f1game.models.config import ROOT, ModelConfig, load_model_config
from f1game.models.data import RaceData, forced_visits, load_dry_races
from f1game.models.race_params import Entry, load_parameters, race_params
from f1game.strategy_checks import (
    Measure,
    StrategyFacts,
    measure,
    pass_chance,
    simulated_data,
)

BATCH = 125
WIN_TIME_TARGET = 1.0
LAP_TIME_TARGET = 0.7
CORRELATION_TARGET = 0.6
SPREAD_TARGET = (80.0, 97.0)
RATE_TARGET = 25.0


@dataclass(frozen=True)
class RealRace:
    track: str
    year: int
    entries: tuple[Entry, ...]
    borrowed_pace: tuple[str, ...]
    """Drivers with no fitted pace, given their team's average."""
    grid: Ints
    finish: Floats
    """Classified position, or nan."""
    stops: Ints
    win_time_s: float
    cautions: dict[str, int]
    lap_error_pct: float
    """Mean absolute error of the lap time model on this race's green laps."""
    lap_bias_pct: float
    lap_shape_error_pct: float
    """The same after removing the race's average offset, which changes no decision."""
    laps_checked: int
    line_at: Floats
    pitted: Bools


@dataclass(frozen=True)
class Simulated:
    position: Ints
    classified: Bools
    retired: Bools
    disqualified: Bools
    stops: Ints
    win_time_s: Floats
    cautions: Ints
    history: History


def real_race(data: RaceData, parameters: dict[str, Any], track: str, year: int) -> RealRace:
    race = data.where((pl.col("circuit") == track) & (pl.col("year") == year))
    # A clean start order: whoever started, by last reported position, closed up.
    cars = race.results.filter(~pl.col("dns")).with_columns(
        slot=pl.coalesce("start_position", "grid")
    )
    cars = cars.sort("slot", "grid", nulls_last=True)
    entries = tuple(zip(cars["driver"], cars["team"], strict=True))
    season = parameters["pace"][str(year)]["entries"]
    known = {(e["driver"], e["team"]) for e in season}
    params = params_for(track, year, entries, parameters)
    numbers = cars["driver_number"].to_list()

    chosen = race.stops.join(
        forced_visits(race.laps), on=["session_key", "driver_number", "lap"], how="anti"
    )
    stops = chosen.group_by("driver_number").len()
    count = dict(stops.iter_rows())
    laps = race.laps
    line_at = np.full((len(numbers), params.laps), np.nan)
    pitted = np.zeros((len(numbers), params.laps), bool)
    for row in laps.select(
        "driver_number",
        "lap",
        "started_at",
        "lap_time_s",
        in_lap=pl.col("exclusions").list.contains("in_lap"),
    ).iter_rows():
        number, lap, started, _, in_lap = row
        if number not in numbers or lap > params.laps:
            continue
        i = numbers.index(number)
        pitted[i, lap - 1] = in_lap
        if lap > 1 and started is not None:
            line_at[i, lap - 2] = started.timestamp()

    errors = lap_errors(
        laps, params, entries, tuple(parameters["traffic_s"][k]["value"] for k in ("close", "near"))
    )
    return RealRace(
        track=track,
        year=year,
        entries=entries,
        borrowed_pace=tuple(d for d, t in entries if (d, t) not in known),
        grid=np.arange(1, len(entries) + 1),
        finish=cars["finish"].cast(pl.Float64).fill_null(np.nan).to_numpy(),
        stops=np.array([count.get(n, 0) for n in numbers]),
        win_time_s=float(cars.filter(pl.col("finish") == 1)["total_time_s"][0]),
        cautions={
            s: race.status.filter(pl.col("status") == s).height for s in ("safety_car", "vsc")
        },
        lap_error_pct=float(np.abs(errors).mean()),
        lap_bias_pct=float(errors.mean()),
        lap_shape_error_pct=float(np.abs(errors - errors.mean()).mean()),
        laps_checked=len(errors),
        line_at=line_at,
        pitted=pitted,
    )


def lap_errors(
    laps: pl.DataFrame,
    params: RaceParams,
    entries: tuple[Entry, ...],
    traffic_s: tuple[float, float],
) -> Floats:
    """Predicted less real, as a % of the real time, for clean green laps. The model is told the
    tyres and the gap to the car ahead, but nothing about how quick the car was that day."""
    index = {d: i for i, (d, _) in enumerate(entries)}
    rows = laps.filter(
        pl.col("usable") & pl.col("compound").is_in(COMPOUNDS) & pl.col("driver").is_in(list(index))
    ).drop_nulls("tyre_age")
    tyre = np.array([COMPOUNDS.index(c) for c in rows["compound"]])
    car = np.array([index[d] for d in rows["driver"]])
    age, lap = rows["tyre_age"].to_numpy(), rows["lap"].to_numpy()
    gap = rows["gap_s"].fill_null(np.inf).to_numpy()
    t, (close, near) = params.tyres, traffic_s
    predicted = (
        params.base_lap_s * (1 + params.cars.pace_pct[car] / 100)
        + params.fuel_s * (1 - (lap - 1) / params.laps)
        + t.offset_s[tyre]
        + t.wear_s_per_lap[tyre] * age
        + t.cliff_s_per_lap[tyre] * np.maximum(age - t.cliff_age[tyre], 0)
        + np.where(gap <= 1.0, close, np.where(gap <= 2.0, near, 0))
    )
    real = rows["lap_time_s"].to_numpy()
    return np.asarray((predicted / real - 1) * 100)


def params_for(
    track: str, year: int, entries: tuple[Entry, ...], parameters: dict[str, Any]
) -> RaceParams:
    return race_params(track, year, entries, parameters)


def _batch(job: tuple[RaceParams, Ints, int, int]) -> Simulated:
    params, grid, first, count = job
    seeds = np.arange(first, first + count)
    history = History.empty(count, params)
    end = run(params, seeds, np.tile(grid, (count, 1)), choose_rivals(seeds, params), history)
    result = classify(end)
    won = np.where(result.position == 1, result.time_s, np.inf).min(axis=1)
    return Simulated(
        result.position,
        result.classified,
        result.retired,
        result.disqualified,
        end.stops,
        won,
        history.cautions,
        history,
    )


def simulate(jobs: list[tuple[RaceParams, Ints]], races: int) -> list[Simulated]:
    """Each job's races, spread over the processor's cores."""
    batches = [
        (params, grid, 1_000_000 * i + first, min(BATCH, races - first))
        for i, (params, grid) in enumerate(jobs)
        for first in range(0, races, BATCH)
    ]
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        done = list(pool.map(_batch, batches))
    each = len(batches) // len(jobs)
    out = []
    for i in range(len(jobs)):
        mine = done[i * each : (i + 1) * each]

        def joined(name: str, parts: list[Simulated] = mine) -> Any:  # noqa: ANN401
            return np.concatenate([getattr(p, name) for p in parts])

        out.append(
            Simulated(
                position=joined("position"),
                classified=joined("classified"),
                retired=joined("retired"),
                disqualified=joined("disqualified"),
                stops=joined("stops"),
                win_time_s=joined("win_time_s"),
                cautions=joined("cautions"),
                history=History(
                    **{
                        f.name: np.concatenate([getattr(p.history, f.name) for p in mine])
                        for f in fields(History)
                    }
                ),
            )
        )
    return out


@dataclass(frozen=True)
class RaceCheck:
    real: RealRace
    win_time_s: float
    """Median of simulated races without a safety car."""
    real_stops: int
    sim_stops: int
    stop_shares: list[float]
    correlation: float
    """Average, over simulated races, of the rank correlation with the real result."""
    expected_correlation: float
    """The same for the average simulated position."""
    inside: int
    finishers: int
    outside: list[str]

    @property
    def win_error_pct(self) -> float:
        return (self.win_time_s / self.real.win_time_s - 1) * 100


def check_race(real: RealRace, sim: Simulated) -> RaceCheck:
    finished = ~np.isnan(real.finish)
    correlations = []
    for position, classified in zip(sim.position, sim.classified, strict=True):
        both = finished & classified
        if both.sum() > 2:
            correlations.append(_rank_correlation(position[both], real.finish[both]))
    position = np.where(sim.classified, sim.position, np.nan).astype(float)
    low, high = np.nanpercentile(position[:, finished], [5, 95], axis=0)
    inside = (real.finish[finished] >= low) & (real.finish[finished] <= high)
    names = [d for (d, _), f in zip(real.entries, finished, strict=True) if f]
    counts = np.bincount(sim.stops[sim.classified])
    return RaceCheck(
        real=real,
        win_time_s=float(np.median(sim.win_time_s[sim.cautions[:, 0] == 0])),
        real_stops=int(np.bincount(real.stops[finished]).argmax()),
        sim_stops=int(counts.argmax()),
        stop_shares=(counts / counts.sum()).tolist(),
        correlation=float(np.mean(correlations)),
        expected_correlation=_rank_correlation(
            np.nanmean(position[:, finished], axis=0), real.finish[finished]
        ),
        inside=int(inside.sum()),
        finishers=int(finished.sum()),
        outside=[
            f"{n} (P{f:.0f}, simulated P{a:.0f}-P{b:.0f})"
            for n, f, a, b, ok in zip(names, real.finish[finished], low, high, inside, strict=True)
            if not ok
        ],
    )


def _rank_correlation(a: Floats | Ints, b: Floats | Ints) -> float:
    return float(np.corrcoef(rankdata(a), rankdata(b))[0, 1])


def racing_facts(line_at: Floats, pitted: Bools) -> dict[str, float]:
    """How closely cars race, by the same rules for real and simulated races.

    `line_at` is indexed [car, lap]. A pass is a pair within 1.5 s at the line that is reversed a
    lap later with neither stopping. Laps slowed by a caution are left out.
    """
    seen = ~np.isnan(line_at).all(axis=0)
    line_at, pitted = line_at[:, seen], pitted[:, seen]
    leader = np.nanmin(line_at, axis=0)
    lap_time = np.diff(leader)
    normal = lap_time < 1.1 * np.nanmedian(lap_time)
    passes = chances = close = near = cars = 0
    for lap in range(1, line_at.shape[1] - 1):
        if not (normal[lap - 1] and normal[lap]):
            continue
        now, then = line_at[:, lap], line_at[:, lap + 1]
        order = np.argsort(now)
        order = order[~np.isnan(now[order])]
        cars += len(order)
        for front, back in pairwise(order):
            gap = now[back] - now[front]
            close += gap <= 1.0
            near += 1.0 < gap <= 2.0
            stopping = pitted[[front, back]][:, [lap, lap + 1]].any()
            if gap <= 1.5 and not stopping and not np.isnan(then[[front, back]]).any():
                chances += 1
                passes += then[back] < then[front]
    return {
        "passes per race": float(passes),
        "pass rate %": 100 * passes / max(chances, 1),
        "within 1 s %": 100 * close / max(cars, 1),
        "1-2 s %": 100 * near / max(cars, 1),
    }


def real_rates(data: RaceData, config: ModelConfig) -> dict[str, float]:
    """Retirements and cautions over every dry race, or as recorded if only some are here."""
    races, recorded = data.races.height, config.all_races
    if races < recorded["races"]:
        return {
            "Safety cars per race": recorded["safety_cars_per_race"],
            "VSCs per race": recorded["vscs_per_race"],
            "Retirements, % of starters": recorded["retirements_pct"],
        }
    started = data.results.filter(~pl.col("dns"))
    return {
        "Safety cars per race": data.status.filter(pl.col("status") == "safety_car").height / races,
        "VSCs per race": data.status.filter(pl.col("status") == "vsc").height / races,
        "Retirements, % of starters": 100 * float(started["dnf"].sum()) / started.height,
    }


def simulated_rates(sims: list[Simulated]) -> dict[str, float]:
    return {
        "Safety cars per race": float(np.mean([s.cautions[:, 0].mean() for s in sims])),
        "VSCs per race": float(np.mean([s.cautions[:, 1].mean() for s in sims])),
        "Retirements, % of starters": float(100 * np.mean([s.retired.mean() for s in sims])),
    }


@dataclass(frozen=True)
class Validation:
    checks: list[RaceCheck]
    sims: list[Simulated]
    real_rates: dict[str, float]
    sim_rates: dict[str, float]


def validate(data: RaceData, config: ModelConfig, years: list[int], races: int) -> Validation:
    parameters = load_parameters()
    reals = [real_race(data, parameters, t, y) for y in years for t in config.tracks]
    jobs = [(params_for(r.track, r.year, r.entries, parameters), r.grid) for r in reals]
    sims = simulate(jobs, races)
    checks = [check_race(r, s) for r, s in zip(reals, sims, strict=True)]
    return Validation(checks, sims, real_rates(data, config), simulated_rates(sims))


# --- Strategy checks -------------------------------------------------------------------------

LIMITS = {"wear": 0.02, "offset": 0.3, "dirty air": 0.15, "pit loss": 1.5, "caution": 0.1}
PASSING_LIMIT = 0.25
SIMULATED_RACES_MEASURED = 80
CAVEATS = [
    "Three test races are a sanity check, not proof, and **no longer a fully independent one**. The"
    " first run, in `m3-validation.md`, prompted two changes: wear now varies between races, and"
    " rivals try every close number of stops. The assumed tyre cliff was then moved earlier, on"
    " 2023-2024 evidence but with the 2025 results known, and in M5a later again, to the longest"
    " stints of 2023-2024. Nothing was fitted to the 2025 races, and the model was committed before"
    " this was run.",
    "",
]


@dataclass(frozen=True)
class Comparison:
    check: str
    what: str
    model: float
    real: Measure | None
    simulated: Measure | None
    limit: float
    digits: int

    def verdict(self, other: Measure | None) -> str:
        if other is None:
            return "no data"
        apart = abs(other.value - self.model)
        if apart <= self.limit:
            return "agrees"
        return "unclear" if apart <= 2 * other.error else "**differs**"


def strategy_comparisons(
    parameters: dict[str, Any], real: StrategyFacts, sim: StrategyFacts, tracks: list[str]
) -> list[Comparison]:
    rows = []

    def add(
        check: str,
        what: str,
        fitted: dict[str, Any],
        found: tuple[Measure | None, Measure | None],
        digits: int = 2,
    ) -> None:
        """Real races' scatter and the fit's own uncertainty both blur the comparison."""
        seen = found[0]
        if seen is not None:
            error = float(np.hypot(seen.error, fitted["uncertainty"] or 0))
            seen = Measure(seen.value, error, seen.n)
        limit = LIMITS[check]
        rows.append(Comparison(check, what, fitted["value"], seen, found[1], limit, digits))

    for track in tracks:
        name, here = NAMES.get(track, track), parameters["tracks"][track]
        for c in COMPOUNDS:
            key, tyre = (track, c), here["tyres"][c]
            label = f"{name} {c.lower()}"
            add("wear", label, tyre["wear_s_per_lap"], (real.wear.get(key), sim.wear.get(key)), 3)
            if c != "MEDIUM":
                pair = (real.offset.get(key), sim.offset.get(key))
                add("offset", label, tyre["offset_s"], pair)
        add("pit loss", name, here["pit_loss_s"], (real.pit_loss.get(track), sim.pit_loss[track]))
    for k, label in (("close", "within 1 s"), ("near", "1-2 s behind")):
        add("dirty air", label, parameters["traffic_s"][k], (real.dirty_air[k], sim.dirty_air[k]))
    for k, label in (("safety_car", "safety car"), ("vsc", "VSC")):
        fitted = parameters["cautions"][k]["pit_loss_ratio"]
        add("caution", label, fitted, (real.caution_ratio.get(k), sim.caution_ratio.get(k)))
    return rows


@dataclass(frozen=True)
class Passing:
    what: str
    chances: int
    seen: float
    predicted: float
    simulated: float

    @property
    def verdict(self) -> str:
        noise = 2 * (self.predicted * (1 - self.predicted) / self.chances) ** 0.5
        apart = abs(self.predicted - self.seen)
        if apart <= PASSING_LIMIT * self.seen:
            return "agrees"
        return "unclear" if apart <= noise else "**differs**"


def passing_table(
    real: pl.DataFrame, sim: pl.DataFrame, params: dict[str, RaceParams]
) -> list[Passing]:
    """Passes per chance: seen, predicted by the model for those same chances, and simulated."""
    real = real.filter(pl.col("circuit").is_in(list(params)))
    real = real.with_columns(chance=pl.Series(pass_chance(real, params)))
    gap, quicker = pl.col("gap_s"), pl.col("advantage_s")
    groups = [(NAMES.get(t, t), pl.col("circuit") == t) for t in params]
    groups += [
        ("Under 0.6 s behind", gap < 0.6),
        ("0.6-1.0 s behind", (gap >= 0.6) & (gap < 1.0)),
        ("1.0-1.5 s behind", gap >= 1.0),
        ("Slower than the car ahead", quicker < 0),
        ("Up to 0.5 s a lap quicker", (quicker >= 0) & (quicker < 0.5)),
        ("Over 0.5 s a lap quicker", quicker >= 0.5),
    ]
    rows = []
    for what, chosen in groups:
        a, b = real.filter(chosen), sim.filter(chosen)
        if a.height and b.height:
            rows.append(
                Passing(
                    what,
                    a.height,
                    float(a["passed"].to_numpy().mean()),
                    float(a["chance"].to_numpy().mean()),
                    float(b["passed"].to_numpy().mean()),
                )
            )
    return rows


# --- Which races -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Kind:
    title: str
    option: str
    file: str
    caveats: list[str]


KINDS = {
    "training": Kind("M5a training races", "", "m5a-training-check.md", []),
    "test": Kind("M5a, the first three tracks", " --test", "m5a-validation.md", CAVEATS),
    "final": Kind(
        "M5a, the fresh test",
        " --final-test",
        "m5a-final-test.md",
        [
            "Four 2025 races that nothing was fitted or tuned to, downloaded and run once after the"
            " model was committed. Earlier versions did use them for 2025 driver pace and stop"
            " times, and in the dirty air, caution and retirement checks. Four races are a sanity"
            " check, not proof.",
            "",
        ],
    ),
}


def tracks_for(kind: Kind, config: ModelConfig) -> list[str]:
    """Training races at every track, or test races at the old tracks or the new ones alone."""
    if kind is KINDS["training"]:
        return config.tracks
    fresh = kind is KINDS["final"]
    return [t for t in config.tracks if (t in config.held_out) == fresh]


def uncommitted_model() -> str:
    """Changes to anything that decides a simulated race, as git lists them."""
    command = ["git", "status", "--porcelain", "--", "src", "params", "config"]
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True).stdout


def refuse_a_second_run(path: Path, uncommitted: str) -> None:
    if path.exists():
        raise SystemExit(f"The fresh test has been run: see {path}. It counts only once.")
    if uncommitted.strip():
        raise SystemExit(f"Commit the model before the fresh test. Not committed:\n{uncommitted}")


# --- Report ----------------------------------------------------------------------------------


def _verdict(passed: bool) -> str:
    return "pass" if passed else "**miss**"


def report(
    result: Validation,
    comparisons: list[Comparison],
    passing: list[Passing],
    races: int,
    measured: int,
    kind: Kind,
) -> str:
    checks = result.checks
    lines = [
        f"# {kind.title}",
        "",
        f"Generated by `uv run python -m f1game.validation{kind.option}`."
        f" {races:,} simulated races for each real one.",
        "",
        *kind.caveats,
        "## Strategy checks",
        "",
        "Model: the value fitted on 2023-2024. Real: the same measurement on the races checked."
        " Simulated: the same measurement on simulated races, which shows whether the engine"
        " reproduces the value it was given.",
        "",
        f"Real dirty air and caution values come from the {measured} suitable races downloaded."
        " With few races these mean little, above all the caution ones.",
        "",
        "| Check | What | Model | Real | | Simulated | | Limit |",
        "|---|---|---|---|---|---|---|---|",
    ]

    def cell(m: Measure | None, digits: int) -> str:
        return "" if m is None else f"{m.value:.{digits}f} ± {m.error:.{digits}f} (n={m.n:,})"

    for row in comparisons:
        real_cell, sim_cell = cell(row.real, row.digits), cell(row.simulated, row.digits)
        lines.append(
            f"| {row.check.capitalize()} | {row.what} | {row.model:.{row.digits}f} | {real_cell}"
            f" | {row.verdict(row.real)} | {sim_cell} | {row.verdict(row.simulated)}"
            f" | {row.limit:g} |"
        )
    lines += [
        "",
        "### Overtaking",
        "",
        "Chance of a pass per lap, for cars within 1.5 s at the start of it. Predicted: the model"
        " applied to the real chances. Simulated races have their own mix of chances.",
        "",
        "| Group | Real chances | Seen | Predicted | | Simulated |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {p.what} | {p.chances} | {p.seen:.1%} | {p.predicted:.1%} | {p.verdict}"
        f" | {p.simulated:.1%} |"
        for p in passing
    ]
    lines += [
        "",
        "## Section 7 targets",
        "",
        "| Race | Lap time error | Bias | Without bias | Winning time | Real | Error |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in checks:
        r = c.real
        clean = r.cautions["safety_car"] == 0
        lines.append(
            f"| {NAMES.get(r.track, r.track)} {r.year} | {r.lap_error_pct:.2f}%"
            f" {_verdict(r.lap_error_pct <= LAP_TIME_TARGET)} | {r.lap_bias_pct:+.2f}%"
            f" | {r.lap_shape_error_pct:.2f}% | {c.win_time_s:.0f} s | {r.win_time_s:.0f} s | "
            + (
                f"{c.win_error_pct:+.2f}% {_verdict(abs(c.win_error_pct) <= WIN_TIME_TARGET)} |"
                if clean
                else "safety car, not compared |"
            )
        )
    lines += [
        "",
        "| Race | Stops: simulated | Real | Share by stops | Rank correlation | In range |",
        "|---|---|---|---|---|---|",
    ]
    for c in checks:
        shares = ", ".join(f"{n}: {s:.0%}" for n, s in enumerate(c.stop_shares) if s >= 0.005)
        lines.append(
            f"| {NAMES.get(c.real.track, c.real.track)} {c.real.year} | {c.sim_stops}"
            f" | {c.real_stops} | {shares} | {c.correlation:.2f} | {c.inside} of {c.finishers} |"
        )
    matches = sum(c.sim_stops == c.real_stops for c in checks)
    correlation = float(np.mean([c.correlation for c in checks]))
    spread = 100 * sum(c.inside for c in checks) / sum(c.finishers for c in checks)
    lines += [
        "",
        "| Target | Result | |",
        "|---|---|---|",
        f"| Stop count matches at two thirds of races | {matches} of {len(checks)}"
        f" | {_verdict(matches >= 2 * len(checks) / 3)} |",
        f"| Rank correlation at least {CORRELATION_TARGET} | {correlation:.2f}"
        f" | {_verdict(correlation >= CORRELATION_TARGET)} |",
        f"| {SPREAD_TARGET[0]:.0f}-{SPREAD_TARGET[1]:.0f}% of finishes in the 5th-95th"
        f" percentile range | {spread:.0f}%"
        f" | {_verdict(SPREAD_TARGET[0] <= spread <= SPREAD_TARGET[1])} |",
    ]
    for name, value in result.real_rates.items():
        simulated = result.sim_rates[name]
        error = 100 * (simulated / value - 1)
        lines.append(
            f"| {name} within {RATE_TARGET:.0f}% of {value:.2f} | {simulated:.2f} ({error:+.0f}%)"
            f" | {_verdict(abs(error) <= RATE_TARGET)} |"
        )
    outside = [f"{c.real.track}: {', '.join(c.outside)}" for c in checks if c.outside]
    borrowed = sorted({d for c in checks for d in c.real.borrowed_pace})
    lines += ["", f"Finishes outside the range: {'; '.join(outside) or 'none'}."]
    if borrowed:
        lines.append(f"Drivers given their team's average pace: {', '.join(borrowed)}.")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="use the 2025 test races")
    parser.add_argument(
        "--final-test", action="store_true", help="the fresh 2025 races, once the model is final"
    )
    parser.add_argument("--races", type=int, default=1000)
    args = parser.parse_args()
    config = load_model_config()
    kind = KINDS["final" if args.final_test else "test" if args.test else "training"]
    config = replace(config, tracks=tracks_for(kind, config))
    path = ROOT / "reports" / kind.file
    if args.final_test:
        refuse_a_second_run(path, uncommitted_model())
    data = load_dry_races()
    parameters = load_parameters()
    training = pl.col("year").is_in(config.training_years)
    later = args.test or args.final_test
    years = [2025] if later else [config.base_lap_year]
    result = validate(data, config, years, args.races)
    params = {
        c.real.track: params_for(c.real.track, c.real.year, c.real.entries, parameters)
        for c in result.checks
    }
    simulated = simulated_data(
        [
            (c.real.track, params[c.real.track], s.history)
            for c, s in zip(result.checks, result.sims, strict=True)
        ],
        years[0],
        min(args.races, SIMULATED_RACES_MEASURED),
    )
    real_races = data.where(~training if later else training)
    real = measure(real_races, config)
    sim = measure(simulated, config)
    text = report(
        result,
        strategy_comparisons(parameters, real, sim, config.tracks),
        passing_table(real.pairs, sim.pairs, params),
        args.races,
        real_races.races.height,
        kind,
    )
    path.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
