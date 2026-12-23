"""Columns of every clean table. This is the documentation, and tables are built from it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import polars as pl

TIME = pl.Datetime("us", "UTC")
INT, FLOAT, TEXT, BOOL = pl.Int64(), pl.Float64(), pl.String(), pl.Boolean()


@dataclass(frozen=True)
class Column:
    name: str
    dtype: pl.DataType
    description: str


SESSION = Column("session_key", INT, "OpenF1 key of the race")
DRIVER = Column("driver_number", INT, "Car number")

TABLES: dict[str, tuple[str, tuple[Column, ...]]] = {
    "races": (
        "One row per race",
        (
            SESSION,
            Column("meeting_key", INT, "OpenF1 key of the race weekend"),
            Column("year", INT, "Season"),
            Column("meeting_name", TEXT, "Name of the Grand Prix"),
            Column("circuit", TEXT, "Circuit short name"),
            Column("circuit_key", INT, "OpenF1 key of the circuit"),
            Column("started_at", TIME, "Race start, from race control"),
            Column("finished_at", TIME, "Chequered flag, from race control"),
            Column("laps", INT, "Laps completed by the winner"),
            Column("wet_race", BOOL, "Any driver used intermediate or wet tyres"),
            Column("rain_reported", BOOL, "Any weather sample during the race reported rain"),
            Column("track_temp_c", FLOAT, "Median track temperature during the race"),
            Column("air_temp_c", FLOAT, "Median air temperature during the race"),
        ),
    ),
    "laps": (
        "One row per car per lap. Excluded laps are kept, with the reasons",
        (
            SESSION,
            DRIVER,
            Column("lap", INT, "Lap number, from 1"),
            Column("started_at", TIME, "Approximate start of the lap"),
            Column("lap_time_s", FLOAT, "Lap time; null when OpenF1 has none"),
            Column("sector_1_s", FLOAT, "Sector 1 time"),
            Column("sector_2_s", FLOAT, "Sector 2 time"),
            Column("sector_3_s", FLOAT, "Sector 3 time"),
            Column("stint", INT, "Stint number, from 1"),
            Column("compound", TEXT, "Tyre label. Not comparable between tracks"),
            Column("tyre_age", INT, "Laps already on the tyres when the lap began"),
            Column("position", INT, "Race position at the end of the lap"),
            Column("track_status", pl.List(pl.String()), "Non-green statuses during the lap"),
            Column("gap_ahead_s", FLOAT, "Median gap to the car one place ahead; null for leader"),
            Column(
                "line_gap_s",
                FLOAT,
                "Time since any car, lapped or not, last crossed the line, at the lap's start",
            ),
            Column(
                "clean_air",
                BOOL,
                "Both gaps are over the config threshold; null when a gap is unknown",
            ),
            Column("exclusions", pl.List(pl.String()), "Why the lap is unusable for fitting"),
            Column("usable", BOOL, "No exclusions: a clean lap as defined in SPEC 4.4"),
        ),
    ),
    "stints": (
        "One row per car per set of tyres",
        (
            SESSION,
            DRIVER,
            Column("stint", INT, "Stint number, from 1"),
            Column("compound", TEXT, "Tyre label"),
            Column("lap_start", INT, "First lap of the stint"),
            Column("lap_end", INT, "Last lap of the stint"),
            Column("tyre_age_at_start", INT, "Laps already on the tyres when fitted"),
        ),
    ),
    "pit_stops": (
        "One row per trip through the pit lane",
        (
            SESSION,
            DRIVER,
            Column("lap", INT, "The in-lap"),
            Column("exited_at", TIME, "Approximate time of leaving the pit lane"),
            Column("lane_s", FLOAT, "Time in the pit lane"),
            Column("stationary_s", FLOAT, "Time stopped; exists from the 2024 US Grand Prix"),
            Column("track_status", pl.List(pl.String()), "Non-green statuses at that moment"),
            Column(
                "pending_penalty_s",
                FLOAT,
                "Time penalties announced since the car's last stop, probably served at this one",
            ),
        ),
    ),
    "results": (
        "One row per car",
        (
            SESSION,
            DRIVER,
            Column("driver", TEXT, "Three-letter code"),
            Column("team", TEXT, "Team name in that race"),
            Column("grid", INT, "Qualifying grid, which can miss later changes"),
            Column("start_position", INT, "Last position reported before the start"),
            Column("finish", INT, "Classified position; null if not classified"),
            Column("laps", INT, "Laps completed"),
            Column("dnf", BOOL, "Retired"),
            Column("dns", BOOL, "Did not start"),
            Column("dsq", BOOL, "Disqualified"),
            Column("total_time_s", FLOAT, "Race time with penalties; null unless on the lead lap"),
        ),
    ),
    "track_status": (
        "One row per non-green period",
        (
            SESSION,
            Column("status", TEXT, "safety_car, vsc, red_flag or yellow"),
            Column("sector", INT, "Marshalling sector for a yellow; null for the whole track"),
            Column("started_at", TIME, "Start"),
            Column("ended_at", TIME, "End, when the track was declared clear"),
        ),
    ),
}


def build(table: str, rows: Sequence[Mapping[str, Any]]) -> pl.DataFrame:
    """A table from rows holding exactly the documented columns."""
    schema = {c.name: c.dtype for c in TABLES[table][1]}
    for row in rows:
        if row.keys() != schema.keys():
            raise ValueError(f"{table}: columns differ: {sorted(row.keys() ^ schema.keys())}")
    return pl.DataFrame(rows, schema=schema, orient="row")


def markdown() -> str:
    lines = ["# Clean table columns", "", "Generated from `src/f1game/ingest/schema.py`.", ""]
    for name, (purpose, columns) in TABLES.items():
        lines += [
            f"## {name}",
            "",
            f"{purpose}.",
            "",
            "| Column | Type | Meaning |",
            "|---|---|---|",
        ]
        lines += [f"| `{c.name}` | {c.dtype} | {c.description} |" for c in columns]
        lines.append("")
    return "\n".join(lines)
