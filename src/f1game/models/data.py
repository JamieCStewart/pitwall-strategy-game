"""Clean tables for fitting, limited to dry races and split as SPEC section 7 requires."""

from dataclasses import dataclass
from pathlib import Path

import polars as pl

from f1game.models.config import ROOT, ModelConfig


@dataclass(frozen=True)
class RaceData:
    laps: pl.DataFrame
    """Laps with `year`, `circuit`, `race_laps`, `driver`, `team` and `gap_s` added."""
    stops: pl.DataFrame
    results: pl.DataFrame
    status: pl.DataFrame
    races: pl.DataFrame

    def where(self, races: pl.Expr) -> "RaceData":
        kept = self.races.filter(races)
        keys = kept.select("session_key")

        def matching(frame: pl.DataFrame) -> pl.DataFrame:
            return frame.join(keys, on="session_key", how="semi")

        return RaceData(
            laps=matching(self.laps),
            stops=matching(self.stops),
            results=matching(self.results),
            status=matching(self.status),
            races=kept,
        )


def load_dry_races(root: Path = ROOT / "data" / "clean") -> RaceData:
    def table(name: str) -> pl.DataFrame:
        files = sorted((root / name).glob("*.parquet"))
        if not files:
            raise FileNotFoundError(f"no {name} in {root}: run `python -m f1game.ingest` first")
        return pl.concat([pl.read_parquet(f) for f in files])

    return prepare(
        table("races"), table("laps"), table("pit_stops"), table("results"), table("track_status")
    )


def prepare(
    races: pl.DataFrame,
    laps: pl.DataFrame,
    stops: pl.DataFrame,
    results: pl.DataFrame,
    status: pl.DataFrame,
) -> RaceData:
    races = races.filter(~pl.col("wet_race")).rename({"laps": "race_laps"})
    facts = races.select("session_key", "year", "circuit", "race_laps")
    names = results.select("session_key", "driver_number", "driver", "team")
    return RaceData(
        laps=laps.join(facts, on="session_key")
        .join(names, on=["session_key", "driver_number"], how="left")
        .with_columns(gap_s=pl.min_horizontal("gap_ahead_s", "line_gap_s"))
        .sort("session_key", "driver_number", "lap"),
        stops=stops.join(facts, on="session_key"),
        results=results.join(facts, on="session_key"),
        status=status.join(facts, on="session_key"),
        races=races,
    )


def is_training(config: ModelConfig) -> pl.Expr:
    return pl.col("year").is_in(config.training_years)


def is_test(config: ModelConfig) -> pl.Expr:
    return ~is_training(config) & pl.col("circuit").is_in([*config.tracks, *config.held_out])


def forced_visits(laps: pl.DataFrame) -> pl.DataFrame:
    """Laps on which a car entered the pit lane without choosing to: under a red flag, or with
    nearly the whole field, as when the safety car leads everyone through it."""
    in_lap = pl.col("exclusions").list.contains("in_lap")
    everyone = in_lap.mean().over("session_key", "lap") >= 0.8
    red = pl.col("track_status").list.contains("red_flag")
    return laps.filter(in_lap & (everyone | red)).select("session_key", "driver_number", "lap")
