"""Turn the raw responses for one race into clean tables."""

import os
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median

import polars as pl

from f1game.ingest.client import Row
from f1game.ingest.config import CleanConfig
from f1game.ingest.races import RawRace
from f1game.ingest.schema import build
from f1game.ingest.track_status import (
    StatusPeriod,
    parse_time,
    session_time,
    status_periods,
    statuses_during,
    time_penalties,
)

DRY = {"SOFT", "MEDIUM", "HARD"}
WET = {"INTERMEDIATE", "WET"}
Tables = dict[str, pl.DataFrame]


def clean_race(raw: RawRace, config: CleanConfig) -> Tables:
    key = raw.session["session_key"]
    messages = raw.data["race_control"]
    started = session_time(messages, "SESSION STARTED")
    # A few races (Monza 2023) have no chequered flag message.
    finished = session_time(messages, "CHEQUERED FLAG") or session_time(
        messages, "SESSION FINISHED"
    )
    if started is None or finished is None:
        raise ValueError(f"race {key}: race control has no start or finish")

    # Cars still on track finish their lap after the flag, so statuses stay open a while longer.
    periods = status_periods(messages, finished + timedelta(minutes=5))
    in_race = [w for w in raw.data["weather"] if started <= parse_time(w["date"]) <= finished]
    wet_race = any(s["compound"] in WET for s in raw.data["stints"])

    race = {
        "session_key": key,
        "meeting_key": raw.session["meeting_key"],
        "year": raw.session["year"],
        "meeting_name": raw.meeting["meeting_name"],
        "circuit": raw.session["circuit_short_name"],
        "circuit_key": raw.session["circuit_key"],
        "started_at": started,
        "finished_at": finished,
        "laps": max((r["number_of_laps"] or 0 for r in raw.data["session_result"]), default=None),
        "wet_race": wet_race,
        "rain_reported": any(w["rainfall"] for w in in_race) if in_race else None,
        "track_temp_c": median(w["track_temperature"] for w in in_race) if in_race else None,
        "air_temp_c": median(w["air_temperature"] for w in in_race) if in_race else None,
    }
    status_rows = [
        {
            "session_key": key,
            "status": p.status,
            "sector": p.sector,
            "started_at": p.start,
            "ended_at": p.end,
        }
        for p in periods
    ]
    return {
        "races": build("races", [race]),
        "laps": build("laps", _laps(raw, periods, started, wet_race, config)),
        "stints": build("stints", _stints(raw)),
        "pit_stops": build("pit_stops", _pit_stops(raw, periods)),
        "results": build("results", _results(raw, started)),
        "track_status": build("track_status", status_rows),
    }


def write_tables(tables: Tables, session_key: int, root: Path) -> None:
    """One Parquet file per table and race, so DuckDB can read `<table>/*.parquet`."""
    for name, frame in tables.items():
        path = root / name / f"{session_key}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".part")
        frame.write_parquet(temporary)
        os.replace(temporary, path)


def _by_driver(rows: list[Row]) -> dict[int, list[Row]]:
    grouped: dict[int, list[Row]] = defaultdict(list)
    for row in rows:
        grouped[row["driver_number"]].append(row)
    return grouped


def _laps(
    raw: RawRace,
    periods: list[StatusPeriod],
    started: datetime,
    wet_race: bool,
    config: CleanConfig,
) -> list[Row]:
    stints = _by_driver(raw.data["stints"])
    pit_laps = {(p["driver_number"], p["lap_number"]) for p in raw.data["pit"]}
    # Some races have no pit data. The lap before an out-lap is an in-lap either way.
    pit_laps |= {
        (r["driver_number"], r["lap_number"] - 1) for r in raw.data["laps"] if r["is_pit_out_lap"]
    }
    positions = {d: _timeline(rows) for d, rows in _by_driver(raw.data["position"]).items()}
    intervals = {d: _timeline(rows) for d, rows in _by_driver(raw.data["intervals"]).items()}
    crossings = sorted(
        (parse_time(r["date_start"]), r["driver_number"])
        for r in raw.data["laps"]
        if r["date_start"] and r["lap_number"] > 1
    )
    crossing_times = [c[0] for c in crossings]

    rows: list[Row] = []
    for driver, driver_laps in sorted(_by_driver(raw.data["laps"]).items()):
        driver_laps.sort(key=lambda r: r["lap_number"])
        starts = {
            r["lap_number"]: parse_time(r["date_start"]) for r in driver_laps if r["date_start"]
        }
        for r in driver_laps:
            lap, lap_time = r["lap_number"], r["lap_duration"]
            start = starts.get(lap)
            window_start = start or (started if lap == 1 else None)
            end = starts.get(lap + 1)
            if end is None and window_start and lap_time:
                end = window_start + timedelta(seconds=lap_time)
            stint = next((s for s in stints[driver] if s["lap_start"] <= lap <= s["lap_end"]), None)
            compound = stint["compound"] if stint else None
            status = statuses_during(periods, window_start, end) if window_start and end else None
            position = _position_at(positions.get(driver), end) if end else None
            start_position = (
                _position_at(positions.get(driver), window_start) if window_start else None
            )
            gap = _median_gap(intervals.get(driver), window_start, end)
            line_gap = _line_gap(crossings, crossing_times, start, driver) if lap > 1 else None
            leading = position == 1 and start_position == 1

            clean_air: bool | None
            threshold = config.clean_air_gap_s
            if (gap is not None and not leading and gap <= threshold) or (
                line_gap is not None and line_gap <= threshold
            ):
                clean_air = False
            elif line_gap is None or (gap is None and not leading):
                clean_air = None
            else:
                clean_air = True

            exclusions = [
                reason
                for reason, applies in {
                    "no_lap_time": lap_time is None,
                    "lap_1": lap == 1,
                    "in_lap": (driver, lap) in pit_laps,
                    "out_lap": bool(r["is_pit_out_lap"]) or (driver, lap - 1) in pit_laps,
                    "unknown_status": status is None,
                    "unknown_tyre": compound not in DRY | WET,
                    "wet_tyre": compound in WET,
                    "wet_race": wet_race,
                }.items()
                if applies
            ] + (status or [])
            rows.append(
                {
                    "session_key": r["session_key"],
                    "driver_number": driver,
                    "lap": lap,
                    "started_at": start,
                    "lap_time_s": lap_time,
                    "sector_1_s": r["duration_sector_1"],
                    "sector_2_s": r["duration_sector_2"],
                    "sector_3_s": r["duration_sector_3"],
                    "stint": stint["stint_number"] if stint else None,
                    "compound": compound,
                    "tyre_age": stint["tyre_age_at_start"] + lap - stint["lap_start"]
                    if stint and stint["tyre_age_at_start"] is not None
                    else None,
                    "position": position,
                    "track_status": status,
                    "gap_ahead_s": None if leading else gap,
                    "line_gap_s": line_gap,
                    "clean_air": clean_air,
                    "exclusions": exclusions,
                    "usable": False,
                }
            )
    _mark_outliers(rows, config)
    for row in rows:
        row["usable"] = not row["exclusions"]
    return rows


Timeline = tuple[list[datetime], list[Row]]


def _timeline(rows: list[Row]) -> Timeline:
    ordered = sorted(rows, key=lambda r: r["date"])
    return [parse_time(r["date"]) for r in ordered], ordered


def _position_at(timeline: Timeline | None, at: datetime) -> int | None:
    if timeline is None:
        return None
    index = bisect_right(timeline[0], at) - 1
    return int(timeline[1][index]["position"]) if index >= 0 else None


def _median_gap(
    timeline: Timeline | None, start: datetime | None, end: datetime | None
) -> float | None:
    """Median numeric interval in the window. Null and "+1 LAP" readings carry no gap in seconds."""
    if timeline is None or start is None or end is None:
        return None
    times, rows = timeline
    window = rows[bisect_left(times, start) : bisect_left(times, end)]
    gaps = [r["interval"] for r in window if isinstance(r["interval"], int | float)]
    return float(median(gaps)) if gaps else None


def _line_gap(
    crossings: list[tuple[datetime, int]], times: list[datetime], at: datetime | None, driver: int
) -> float | None:
    if at is None:
        return None
    index = bisect_left(crossings, (at, driver)) - 1
    while index >= 0 and crossings[index][1] == driver:
        index -= 1
    # The first car over the line has nobody ahead of it: a whole lap of clear track.
    return (at - times[index]).total_seconds() if index >= 0 else float("inf")


def _mark_outliers(rows: list[Row], config: CleanConfig) -> None:
    """Flag very slow laps, and laps far from the trend of the same driver's stint."""
    typical = [row["lap_time_s"] for row in rows if not row["exclusions"]]
    if typical:
        limit = config.outlier_max_ratio * median(typical)
        for row in rows:
            if not row["exclusions"] and row["lap_time_s"] > limit:
                row["exclusions"].append("outlier")
    stints: dict[tuple[int, int], list[Row]] = defaultdict(list)
    for row in rows:
        if not row["exclusions"]:
            stints[row["driver_number"], row["stint"]].append(row)
    for laps in stints.values():
        if len(laps) < config.outlier_min_laps:
            continue
        points = [(row["lap"], row["lap_time_s"]) for row in laps]
        # Theil-Sen line: the outliers being looked for barely move it.
        slope = median((y2 - y1) / (x2 - x1) for x1, y1 in points for x2, y2 in points if x2 > x1)
        level = median(y - slope * x for x, y in points)
        residuals = [y - level - slope * x for x, y in points]
        scale = max(1.4826 * median(abs(r) for r in residuals), config.outlier_min_scale_s)
        for row, residual in zip(laps, residuals, strict=True):
            if abs(residual) > config.outlier_mads * scale:
                row["exclusions"].append("outlier")


def _stints(raw: RawRace) -> list[Row]:
    return [
        {
            "session_key": s["session_key"],
            "driver_number": s["driver_number"],
            "stint": s["stint_number"],
            "compound": s["compound"],
            "lap_start": s["lap_start"],
            "lap_end": s["lap_end"],
            "tyre_age_at_start": s["tyre_age_at_start"],
        }
        for s in sorted(raw.data["stints"], key=lambda s: (s["driver_number"], s["stint_number"]))
    ]


def _pit_stops(raw: RawRace, periods: list[StatusPeriod]) -> list[Row]:
    rows = []
    pending = time_penalties(raw.data["race_control"])
    for p in sorted(raw.data["pit"], key=lambda p: p["date"]):
        at = parse_time(p["date"])
        mine = [x for x in pending if x[1] == p["driver_number"] and x[0] <= at]
        pending = [x for x in pending if x not in mine]
        rows.append(
            {
                "session_key": p["session_key"],
                "driver_number": p["driver_number"],
                "lap": p["lap_number"],
                "entered_at": at,
                "lane_s": p["lane_duration"],
                "stationary_s": p["stop_duration"],
                "track_status": statuses_during(periods, at, at + timedelta(microseconds=1)),
                "pending_penalty_s": float(sum(x[2] for x in mine)),
            }
        )
    return rows


def _results(raw: RawRace, started: datetime) -> list[Row]:
    drivers = {d["driver_number"]: d for d in raw.data["drivers"]}
    grid = {g["driver_number"]: g["position"] for g in raw.data["starting_grid"]}
    positions = {d: _timeline(rows) for d, rows in _by_driver(raw.data["position"]).items()}
    rows = []
    for r in raw.data["session_result"]:
        number = r["driver_number"]
        driver = drivers.get(number, {})
        duration = r["duration"]
        rows.append(
            {
                "session_key": r["session_key"],
                "driver_number": number,
                "driver": driver.get("name_acronym"),
                "team": driver.get("team_name"),
                "grid": grid.get(number),
                "start_position": _position_at(positions.get(number), started),
                "finish": r["position"],
                "laps": r["number_of_laps"],
                "dnf": r["dnf"],
                "dns": r["dns"],
                "dsq": r["dsq"],
                "total_time_s": float(duration) if isinstance(duration, int | float) else None,
            }
        )
    return rows
