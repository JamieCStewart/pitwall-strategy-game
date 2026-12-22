"""Consistency checks on one cleaned race. Problems are reported, never repaired."""

import re
from dataclasses import dataclass
from itertools import pairwise
from statistics import median

import polars as pl

from f1game.ingest.clean import Tables
from f1game.ingest.client import Row
from f1game.ingest.races import RawRace

TOTAL_TIME_TOLERANCE_S = 1.0
SECTOR_TOLERANCE_S = 0.01
START_TOLERANCE_S = 1.0
LANE_RANGE_S = (10.0, 60.0)
PENALTY = re.compile(r"(\d+) SECOND TIME PENALTY FOR CAR (\d+)")


@dataclass(frozen=True)
class Check:
    name: str
    problems: list[str]
    checked: str
    """What was compared, so that a pass on no data is visible."""

    @property
    def ok(self) -> bool:
        return not self.problems


def run_checks(raw: RawRace, tables: Tables) -> list[Check]:
    laps, results = tables["laps"], tables["results"]
    names = {r["driver_number"]: r["driver"] or r["driver_number"] for r in results.to_dicts()}
    by_driver: dict[int, list[Row]] = {n: [] for n in names}
    for row in laps.sort("lap").to_dicts():
        by_driver.setdefault(row["driver_number"], []).append(row)
    who = {n: str(names.get(n, n)) for n in by_driver}
    return [
        _endpoints(raw),
        _lap_counts(results, by_driver, who),
        _lap_times(laps, by_driver, who),
        _sectors(laps, who),
        _start_times(by_driver, who),
        _stint_cover(by_driver, who),
        _stints_match_stops(tables, who),
        _out_laps(raw, who),
        _pit_times(tables["pit_stops"], who),
        _total_times(raw, results, by_driver, who),
        _finish_order(results, by_driver, who),
        _grid(results, who),
        _gaps(laps, who),
    ]


def _endpoints(raw: RawRace) -> Check:
    empty = [f"no rows from {name}" for name, rows in raw.data.items() if not rows]
    return Check("Every endpoint returned data", empty, f"{len(raw.data)} endpoints")


def _lap_counts(
    results: pl.DataFrame, by_driver: dict[int, list[Row]], who: dict[int, str]
) -> Check:
    problems = []
    for r in results.to_dicts():
        rows = by_driver[r["driver_number"]]
        numbers = [row["lap"] for row in rows]
        name = who[r["driver_number"]]
        if numbers != list(range(1, len(numbers) + 1)):
            problems.append(f"{name}: lap numbers have gaps or repeats")
        # A retiring car also has a row for the lap it never finished.
        if len(numbers) - (r["laps"] or 0) not in ((0, 1) if r["dnf"] else (0,)):
            problems.append(f"{name}: {len(numbers)} lap rows, official result {r['laps']}")
    return Check("Lap rows match the official lap count", problems, f"{len(results)} cars")


def _lap_times(laps: pl.DataFrame, by_driver: dict[int, list[Row]], who: dict[int, str]) -> Check:
    problems = [
        f"{who[d]}: no lap time for lap {row['lap']}"
        for d, rows in by_driver.items()
        for row in rows
        if row["lap_time_s"] is None
    ]
    return Check("Every lap has a time", problems, f"{len(laps)} laps")


def _sectors(laps: pl.DataFrame, who: dict[int, str]) -> Check:
    full = laps.drop_nulls(["lap_time_s", "sector_1_s", "sector_2_s", "sector_3_s"])
    problems = [
        f"{who[r['driver_number']]} lap {r['lap']}: sectors differ from the lap time"
        for r in full.to_dicts()
        if abs(r["sector_1_s"] + r["sector_2_s"] + r["sector_3_s"] - r["lap_time_s"])
        > SECTOR_TOLERANCE_S
    ]
    return Check("Sector times add up to the lap time", problems, f"{len(full)} laps")


def _start_times(by_driver: dict[int, list[Row]], who: dict[int, str]) -> Check:
    problems, count = [], 0
    for d, rows in by_driver.items():
        for a, b in pairwise(rows):
            if a["started_at"] and b["started_at"] and a["lap_time_s"]:
                count += 1
                drift = (b["started_at"] - a["started_at"]).total_seconds() - a["lap_time_s"]
                if abs(drift) > START_TOLERANCE_S:
                    problems.append(f"{who[d]} lap {a['lap']}: start times are {drift:+.1f} s out")
    return Check("Lap start times agree with lap times within 1 s", problems, f"{count} laps")


def _stint_cover(by_driver: dict[int, list[Row]], who: dict[int, str]) -> Check:
    problems = [
        f"{who[d]}: lap {row['lap']} has no stint, so no known tyre"
        for d, rows in by_driver.items()
        for row in rows
        if row["compound"] is None
    ]
    return Check("Every lap belongs to a stint", problems, f"{len(by_driver)} cars")


def _stints_match_stops(tables: Tables, who: dict[int, str]) -> Check:
    stops = {(r["driver_number"], r["lap"]) for r in tables["pit_stops"].to_dicts()}
    changes = {
        (r["driver_number"], r["lap_start"] - 1)
        for r in tables["stints"].to_dicts()
        if r["stint"] > 1
    }
    problems = [
        f"{who.get(d, d)}: new stint after lap {lap} without a stop"
        for d, lap in sorted(changes - stops)
    ]
    problems += [
        f"{who.get(d, d)}: pit lane on lap {lap} without a new stint"
        for d, lap in sorted(stops - changes)
    ]
    return Check("Tyre changes match pit stops", problems, f"{len(stops)} stops")


def _out_laps(raw: RawRace, who: dict[int, str]) -> Check:
    flagged = {
        (r["driver_number"], r["lap_number"]) for r in raw.data["laps"] if r["is_pit_out_lap"]
    }
    ran = {(r["driver_number"], r["lap_number"]) for r in raw.data["laps"]}
    expected = {(p["driver_number"], p["lap_number"] + 1) for p in raw.data["pit"]} & ran
    problems = [
        f"{who.get(d, d)}: lap {lap} out-lap flag disagrees with pit stops"
        for d, lap in sorted(flagged ^ expected)
    ]
    return Check("Out-lap flags match pit stops", problems, f"{len(expected)} out-laps")


def _pit_times(stops: pl.DataFrame, who: dict[int, str]) -> Check:
    problems = []
    for r in stops.to_dicts():
        name = f"{who.get(r['driver_number'], r['driver_number'])} lap {r['lap']}"
        if r["lane_s"] is None:
            problems.append(f"{name}: no pit lane time")
        elif not LANE_RANGE_S[0] <= r["lane_s"] <= LANE_RANGE_S[1]:
            problems.append(f"{name}: pit lane time of {r['lane_s']:.1f} s")
    without = stops["stationary_s"].null_count()
    return Check(
        "Pit lane times are present and plausible",
        problems,
        f"{len(stops)} stops, {without} without a stationary time",
    )


def _total_times(
    raw: RawRace, results: pl.DataFrame, by_driver: dict[int, list[Row]], who: dict[int, str]
) -> Check:
    """Official time minus summed laps should be the same small offset for every car.

    A larger difference is accepted only when it equals time penalties announced by race control.
    """
    announced: dict[int, list[int]] = {}
    for m in raw.data["race_control"]:
        if found := PENALTY.search(m["message"]):
            announced.setdefault(int(found[2]), []).append(int(found[1]))
    differences = {}
    for r in results.drop_nulls("total_time_s").to_dicts():
        times = [row["lap_time_s"] for row in by_driver[r["driver_number"]]]
        if times and None not in times:
            differences[r["driver_number"]] = r["total_time_s"] - sum(times)
    offset = median(differences.values()) if differences else 0.0
    problems, penalised = [], 0
    for d, difference in differences.items():
        extra = difference - offset
        if abs(extra) <= TOTAL_TIME_TOLERANCE_S:
            continue
        if abs(extra - sum(announced.get(d, []))) <= TOTAL_TIME_TOLERANCE_S:
            penalised += 1
            continue
        problems.append(f"{who[d]}: official time is {extra:+.1f} s from the summed laps")
    return Check(
        "Summed laps match the official race time",
        problems,
        f"{len(differences)} cars with a full set of times, "
        f"{penalised} explained by an announced penalty",
    )


def _finish_order(
    results: pl.DataFrame, by_driver: dict[int, list[Row]], who: dict[int, str]
) -> Check:
    problems, count = [], 0
    for r in results.drop_nulls("finish").to_dicts():
        rows = by_driver[r["driver_number"]]
        last = rows[-1]["position"] if rows else None
        count += 1
        if last != r["finish"]:
            problems.append(
                f"{who[r['driver_number']]}: P{last} at the end of the last lap, "
                f"classified P{r['finish']}"
            )
    return Check("Positions on the road match the classification", problems, f"{count} cars")


def _grid(results: pl.DataFrame, who: dict[int, str]) -> Check:
    problems = [
        f"{who[r['driver_number']]}: grid {r['grid']}, but P{r['start_position']} before the start"
        for r in results.to_dicts()
        if r["grid"] is None or r["grid"] != r["start_position"]
    ]
    return Check("Grid matches positions before the start", problems, f"{len(results)} cars")


def _gaps(laps: pl.DataFrame, who: dict[int, str]) -> Check:
    usable = laps.filter("usable")
    unknown = usable.filter(pl.col("clean_air").is_null())
    problems = [
        f"{who[r['driver_number']]}: gap unknown on usable lap {r['lap']}"
        for r in unknown.to_dicts()
    ]
    return Check("Gaps are known on usable laps", problems, f"{len(usable)} laps")
