"""Charts for the model report."""

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import polars as pl
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from f1game.models.config import ModelConfig
from f1game.models.estimate import robust_spread
from f1game.models.fit import Models
from f1game.models.laptime import COMPOUNDS, fuel_effect

BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
COLOURS = {"SOFT": BLUE, "MEDIUM": ORANGE, "HARD": AQUA}
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
NAMES = {"Catalunya": "Barcelona"}
MIN_POINT_LAPS = 8

plt.rcParams.update(
    {
        "font.size": 10,
        "axes.edgecolor": GRID,
        "axes.labelcolor": MUTED,
        "axes.titlecolor": INK,
        "axes.titlelocation": "left",
        "axes.titlesize": 11,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.color": GRID,
        "grid.linewidth": 0.8,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "lines.linewidth": 2,
        "lines.solid_capstyle": "round",
        "figure.dpi": 150,
        "legend.frameon": False,
        "legend.labelcolor": INK,
    }
)


def draw_all(models: Models, config: ModelConfig, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, figure in {
        "tyres": tyre_curves(models, config),
        "pace": pace(models),
        "residuals": residual_charts(models, config),
        "overtaking": overtaking(models, config),
    }.items():
        figure.savefig(folder / f"{name}.png", bbox_inches="tight", facecolor="white")
        plt.close(figure)


def _panels(count: int, height: float, **options: Any) -> tuple[Figure, list[Axes]]:  # noqa: ANN401
    """Up to four charts to a row."""
    columns = min(count, 4)
    rows = -(-count // columns)
    figure, grid = plt.subplots(
        rows, columns, figsize=(12, height * rows), layout="constrained", squeeze=False, **options
    )
    axes = list(grid.flat)
    for spare in axes[count:]:
        spare.set_visible(False)
    return figure, axes[:count]


def _track_residuals(models: Models, track: str) -> pl.DataFrame:
    """Clean-air laps at a track, with the tyre effect each implies and the model's error."""
    fit = models.track_fits[track]
    laps = models.training.laps.filter(
        (pl.col("circuit") == track) & pl.col("usable") & pl.col("clean_air")
    )
    level = [
        fit.level.get(car, float("nan"))
        for car in zip(laps["session_key"], laps["driver_number"], strict=True)
    ]
    actual = laps["lap_time_s"].to_numpy()
    fuel = fuel_effect(laps, fit.fuel_s_per_kg, fit.fuel_kg)
    return laps.with_columns(
        tyre_s=pl.Series(actual - fuel - np.array(level)),
        error_s=pl.Series(actual - fit.predict(laps)),
    )


def tyre_curves(models: Models, config: ModelConfig) -> Figure:
    figure, axes = _panels(len(config.tracks), 4.4, sharey=True)
    for axis, track in zip(axes, config.tracks, strict=True):
        laps = _track_residuals(models, track)
        for compound in COMPOUNDS:
            tyre, colour = models.tyres[track][compound], COLOURS[compound]
            cliff = tyre.cliff_age.value

            def curve(age: Any, tyre: Any = tyre, cliff: float = cliff) -> Any:  # noqa: ANN401
                beyond = tyre.cliff_s_per_lap.value * np.maximum(age - cliff, 0)
                return tyre.offset_s.value + tyre.wear_s_per_lap.value * age + beyond

            ages, extra = np.linspace(0, cliff, 50), np.linspace(cliff, cliff + 5, 20)
            pooled = tyre.wear_s_per_lap.source == "pooled"
            label = f"{compound.title()} (borrowed)" if pooled else compound.title()
            axis.plot(ages, curve(ages), color=colour, label=label, alpha=0.55 if pooled else 1)
            axis.plot(extra, curve(extra), color=colour, linestyle=(0, (1.5, 2)), linewidth=1.5)
            points = (
                laps.filter(pl.col("compound") == compound)
                .group_by(bin=pl.col("tyre_age") // 3)
                .agg(pl.col("tyre_age").mean(), pl.col("tyre_s").median(), pl.len())
                .filter(pl.col("len") >= MIN_POINT_LAPS)
            )
            axis.scatter(
                points["tyre_age"],
                points["tyre_s"],
                s=34,
                color=colour,
                edgecolor="white",
                zorder=3,
            )
        axis.set_title(NAMES.get(track, track))
        axis.set_xlabel("Tyre age (laps)")
        axis.set_ylim(-1, 5)
        axis.legend(loc="upper left")
    axes[0].set_ylabel("Seconds slower than a new medium")
    figure.suptitle(
        "Tyre curves: dots are typical laps, dotted ends are the assumed cliff",
        x=0.01,
        ha="left",
        color=INK,
    )
    return figure


def pace(models: Models) -> Figure:
    figure, axes = _panels(len(models.pace), 6.2, sharex=True)
    for axis, (year, season) in zip(axes, models.pace.items(), strict=True):
        entries = list(season.gap_pct.items())
        repeated = {d for (d, _) in season.gap_pct if sum(o == d for o, _ in season.gap_pct) > 1}
        rows = np.arange(len(entries))
        values = np.array([e.value for _, e in entries])
        errors = np.array([2 * (e.uncertainty or 0) for _, e in entries])
        axis.hlines(rows, values - errors, values + errors, color=BLUE, alpha=0.35)
        axis.scatter(values, rows, s=40, color=BLUE, edgecolor="white", zorder=3)
        labels = [
            f"{d} ({t.removesuffix(' F1 Team').removesuffix(' Racing')})" if d in repeated else d
            for (d, t), _ in entries
        ]
        axis.set_yticks(rows, labels)
        axis.invert_yaxis()
        axis.grid(axis="y", visible=False)
        axis.set_title(f"{year}" + ("" if year != 2025 else " (without the test races)"))
        axis.set_xlabel("Gap to the fastest (% of lap time)")
    figure.suptitle(
        "Race pace by driver, with two standard errors either side", x=0.01, ha="left", color=INK
    )
    return figure


def residual_charts(models: Models, config: ModelConfig) -> Figure:
    figure, grid = plt.subplots(
        2,
        len(config.tracks),
        figsize=(4 * len(config.tracks), 6.4),
        layout="constrained",
        sharex="row",
        sharey="row",
    )
    for column, track in enumerate(config.tracks):
        laps = _track_residuals(models, track).filter(pl.col("error_s").is_finite())
        errors = laps["error_s"].to_numpy()
        top, bottom = grid[0, column], grid[1, column]
        top.hist(errors, bins=np.arange(-2, 2.01, 0.1), color=BLUE, edgecolor="white", density=True)
        top.set_title(f"{NAMES.get(track, track)}: typical error {robust_spread(errors):.2f} s")
        top.set_xlabel("Actual minus predicted lap time (s)")
        by_lap = (
            laps.group_by(bin=pl.col("lap") // 4)
            .agg(
                pl.col("lap").mean(),
                pl.col("error_s").median(),
                low=pl.col("error_s").quantile(0.25),
                high=pl.col("error_s").quantile(0.75),
                n=pl.len(),
            )
            .filter(pl.col("n") >= MIN_POINT_LAPS)
            .sort("lap")
        )
        bottom.axhline(0, color=MUTED, linewidth=1.2, linestyle=(0, (4, 3)))
        bottom.fill_between(by_lap["lap"], by_lap["low"], by_lap["high"], color=BLUE, alpha=0.12)
        bottom.plot(by_lap["lap"], by_lap["error_s"], color=BLUE)
        bottom.set_xlabel("Lap of the race")
    grid[0, 0].set_ylabel("Share of laps (density)")
    grid[1, 0].set_ylabel("Error (s): median, middle half")
    figure.suptitle(
        "What the lap time model misses, on clean-air laps", x=0.01, ha="left", color=INK
    )
    return figure


def overtaking(models: Models, config: ModelConfig) -> Figure:
    figure, axes = _panels(len(config.tracks), 3.8, sharey=True)
    advantage = np.linspace(-1, 2.5, 100)
    for axis, track in zip(axes, config.tracks, strict=True):
        for color, low, high in ((ORANGE, 0.0, 0.7), (BLUE, 0.7, 1.5)):
            pairs = models.overtaking_pairs.filter(
                (pl.col("circuit") == track)
                & pl.col("advantage_s").is_between(-1, 2.5)
                & (pl.col("gap_s") >= low)
                & (pl.col("gap_s") < high)
            )
            middle = float(pairs["gap_s"].to_numpy().mean())
            chance = models.overtaking.chance(track, advantage, np.full(len(advantage), middle))
            axis.plot(advantage, 100 * chance, color=color, label=f"{low:g}-{high:g} s behind")
            points = (
                pairs.group_by(bin=(pl.col("advantage_s") * 2).floor())
                .agg(pl.col("advantage_s").mean(), pl.col("passed").mean(), pl.len())
                .filter(pl.col("len") >= MIN_POINT_LAPS)
            )
            axis.scatter(
                points["advantage_s"],
                100 * points["passed"].to_numpy(),
                s=40,
                color=color,
                edgecolor="white",
                zorder=3,
            )
        axis.set_title(NAMES.get(track, track))
        axis.set_xlabel("Pace advantage of the car behind (s per lap)")
        axis.set_ylim(-3, 103)
    axes[0].set_ylabel("Chance of passing in a lap (%)")
    axes[0].legend(frameon=False, loc="upper left")
    figure.suptitle(
        "Overtaking when within 1.5 s: line is the model, dots are observed",
        x=0.01,
        ha="left",
        color=INK,
    )
    return figure
